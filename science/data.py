"""Normalize science records and assemble reproducible research snapshots."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from html.parser import HTMLParser
import re
import unicodedata
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

SOURCES = ("arxiv", "europe_pmc", "openalex")
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV = "{http://arxiv.org/schemas/atom}"
DOI = re.compile(r"10\.\d{4,}/\S+", re.IGNORECASE)


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in {"p", "br", "div", "sec", "title"}:
            self.parts.append(" ")


def clean(value: str | None) -> str:
    if not value:
        return ""
    parser = _Text()
    parser.feed(value)
    parser.close()
    return " ".join(unicodedata.normalize("NFC", "".join(parser.parts)).split())


def doi(value: str | None) -> str | None:
    value = unquote((value or "").strip()).lower()
    value = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", value)
    return f"doi:{value}" if DOI.fullmatch(value) else None


def arxiv_id(value: str) -> str:
    value = value.split("/abs/", 1)[-1]
    return "arxiv:" + re.sub(r"v\d+$", "", value)


def date_value(value: str | None) -> str | None:
    try:
        return date.fromisoformat((value or "")[:10]).isoformat()
    except ValueError:
        return None


def web_url(value: str | None) -> str | None:
    try:
        parsed = urlsplit(value or "")
        if parsed.scheme in {"https", "http"} and parsed.hostname and not parsed.username:
            return value
    except ValueError:
        pass
    return None


@dataclass(frozen=True)
class Record:
    source: str
    source_id: str
    title: str
    abstract: str
    field: str
    source_field: str
    kind: str
    event_date: str | None
    date_basis: str
    date_precision: str
    url: str | None
    identifiers: tuple[str, ...] = ()
    observed_at: str | None = None


def arxiv_field(category: str) -> str:
    if category.startswith("astro-ph"):
        return "astronomy"
    if category.startswith(("cs.", "stat.", "eess.")):
        return "computing-and-statistics"
    if category.startswith("math"):
        return "mathematics"
    if category.startswith("q-bio"):
        return "biomedicine"
    if category == "cond-mat.mtrl-sci":
        return "materials-science"
    return "physics"


def parse_arxiv(entry: ET.Element, observed_at: str) -> Record | None:
    raw_id = entry.findtext(ATOM + "id", "").strip()
    title = clean(entry.findtext(ATOM + "title"))
    if not raw_id or not title:
        return None
    work_id = arxiv_id(raw_id)
    primary = entry.find(ARXIV + "primary_category")
    category = primary.get("term", "") if primary is not None else ""
    event_date = date_value(entry.findtext(ATOM + "published"))
    ids = tuple(x for x in (work_id, doi(entry.findtext(ARXIV + "doi"))) if x)
    return Record("arxiv", raw_id.split("/abs/", 1)[-1], title,
                  clean(entry.findtext(ATOM + "summary")), arxiv_field(category), category,
                  "preprint", event_date, "initial_submission",
                  "day" if event_date else "unknown", web_url(raw_id), ids, observed_at)


def parse_europe_pmc(row: dict, observed_at: str) -> Record | None:
    db, raw_id = row.get("source"), row.get("id")
    title = clean(row.get("title"))
    if not db or not raw_id or not title:
        return None
    ids = [doi(row.get("doi"))]
    if row.get("pmid") or db == "MED":
        ids.append(f"pmid:{row.get('pmid') or raw_id}")
    ids.append(f"epmc:{db}:{raw_id}")
    versions = (row.get("versionList") or {}).get("version") or []
    if isinstance(versions, dict):
        versions = [versions]
    for version in versions:
        if version.get("source") == "PPR" and version.get("id"):
            ids.append(f"epmc:PPR:{version['id']}")
            ids.append(doi(version.get("doi")))
    relations = (row.get("commentCorrectionList") or {}).get("commentCorrection") or []
    for relation in relations:
        label = re.sub(r"[^a-z]", "", (relation.get("type") or "").lower())
        if label in {"preprintof", "haspreprint", "haspublishedversion", "publishedversionof"}:
            if relation.get("source") in {"MED", "PPR"} and relation.get("id"):
                ids.append(f"epmc:{relation['source']}:{relation['id']}")
    event_date = date_value(row.get("firstPublicationDate"))
    # Europe PMC may infer firstPublicationDate from a partial date.
    # For journal records, corroborate day precision with a dated publication field.
    journal = row.get("journalInfo") or {}
    corroborated = db == "PPR" or event_date in {
        date_value(row.get("electronicPublicationDate") or row.get("elecronicPublicationDate")),
        date_value(row.get("printPublicationDate")),
        date_value(journal.get("printPublicationDate")),
    }
    return Record("europe_pmc", f"{db}:{raw_id}", title, clean(row.get("abstractText")),
                  "biomedicine", str(db), "preprint" if db == "PPR" else "article",
                  event_date, "first_publication",
                  "day" if event_date and corroborated else "unknown",
                  f"https://europepmc.org/article/{db}/{raw_id}",
                  tuple(sorted(set(filter(None, ids)))), observed_at)


def openalex_field(topic: dict) -> tuple[str, str] | None:
    domain = (topic.get("domain") or {}).get("display_name", "").lower()
    field = (topic.get("field") or {}).get("display_name", "").lower()
    if domain in {"life sciences", "health sciences"}:
        return "biomedicine", field
    if domain != "physical sciences" or not field:
        return None
    mapping = {
        "physics and astronomy": "physics",
        "computer science": "computing-and-statistics",
        "materials science": "materials-science",
        "earth and planetary sciences": "earth-and-planetary-sciences",
        "environmental science": "environmental-science",
    }
    if field == "physics and astronomy" and "astronomy" in (topic.get("subfield") or {}).get(
        "display_name", ""
    ).lower():
        return "astronomy", field
    return mapping.get(field, field.replace(" ", "-")), field


def parse_openalex(row: dict, observed_at: str) -> Record | None:
    field = openalex_field(row.get("primary_topic") or {})
    title = clean(row.get("title"))
    work_id = (row.get("id") or "").rsplit("/", 1)[-1]
    if not field or not title or not work_id or row.get("is_retracted"):
        return None
    ids = [doi(row.get("doi"))]
    for location in row.get("locations") or []:
        url = location.get("landing_page_url") or ""
        parsed = urlsplit(url)
        if parsed.hostname in {"arxiv.org", "www.arxiv.org"} and parsed.path.startswith("/abs/"):
            ids.append(arxiv_id(parsed.path))
    index = row.get("abstract_inverted_index") or {}
    words = sorted((position, word) for word, positions in index.items() for position in positions)
    primary = row.get("primary_location") or {}
    return Record(
        "openalex", work_id, title, " ".join(word for _, word in words), *field,
        row.get("type") or "unknown", date_value(row.get("publication_date")),
        "publication", row.get("publication_date_precision") or "unknown",
        web_url(primary.get("landing_page_url")) or web_url(row.get("doi")) or
        f"https://openalex.org/{work_id}", tuple(sorted(set(filter(None, ids)))), observed_at,
    )


def _family_ids(record: Record) -> tuple[str, ...]:
    ids = record.identifiers
    if record.source == "arxiv":
        ids += (arxiv_id(record.source_id),)
    return (*ids, f"record:{record.source}:{record.source_id}")


def _group(records: list[Record], links: list[tuple[str, str]]) -> list[list[Record]]:
    parent: dict[str, str] = {}

    def root(key):
        parent.setdefault(key, key)
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for identity_group in [*links, *map(_family_ids, records)]:
        roots = sorted({root(key) for key in identity_group})
        for key in roots[1:]:
            parent[key] = roots[0]
    groups = defaultdict(list)
    for record in records:
        groups[root(_family_ids(record)[0])].append(record)
    return list(groups.values())


def _title_key(title: str) -> str:
    return re.sub(r"[^\w]+", " ", title.casefold()).strip()


def build_snapshot(batches: list[dict], end: date, as_of: str, links: tuple[dict, ...] = ()) -> dict:
    """Build two completed UTC weeks using only batches observed by the cutoff."""
    start = end - timedelta(days=13)
    split = end - timedelta(days=6)
    covered = defaultdict(set)
    search_hits = Counter()
    attempted = set()
    days = {start + timedelta(days=offset) for offset in range(14)}
    latest: dict[tuple[str, str], Record] = {}
    identifiers: dict[tuple[str, str], set[str]] = defaultdict(set)
    first_seen = {}
    counts = Counter()
    raw_counts = Counter()
    discarded = Counter()
    for batch in sorted(batches, key=lambda item: item["observed_at"]):
        observed_at = batch["observed_at"]
        if observed_at > as_of:
            continue
        source = batch["source"]
        if source not in SOURCES:
            raise ValueError(f"Unsupported research batch: {source}")
        lo, hi = date.fromisoformat(batch["start"]), date.fromisoformat(batch["end"])
        overlap = {day for day in days if lo <= day <= hi}
        if overlap:
            attempted.add(source)
        if batch["status"] != "complete":
            continue
        if overlap:
            covered[source].update(overlap)
            expected = batch.get("reported_total")
            search_hits[source] += expected if expected is not None else batch.get(
                "scanned", len(batch["records"])
            )
        counts[source] += len(batch["records"])
        raw_counts[source] += batch.get("scanned", len(batch["records"]))
        discarded[source] += batch.get("discarded", 0)
        for data in batch["records"]:
            record = Record(**{**data, "identifiers": tuple(data["identifiers"]),
                               "observed_at": observed_at})
            key = (source, record.source_id)
            if record.source != source:
                raise ValueError("Record source differs from batch source")
            first_seen.setdefault(key, observed_at)
            identifiers[key].update(record.identifiers)
            previous = latest.get(key)
            if previous is None or observed_at > previous.observed_at:
                latest[key] = record
            elif observed_at == previous.observed_at and previous != record:
                raise ValueError(f"Conflicting batch records at one cutoff: {key}")
    active = [source for source in SOURCES if covered[source] == days]
    coverage = {}
    for source in SOURCES:
        if source in active:
            status = "complete" if search_hits[source] else "no_results"
        else:
            status = "collection_gap" if source in attempted else "not_collected"
        coverage[source] = {
            "status": status, "days": len(covered[source]),
            "missing_days": sorted(day.isoformat() for day in days - covered[source]),
            "collected_records": counts[source], "scanned": raw_counts[source],
            "discarded": discarded[source],
        }
    records = [
        Record(**{**asdict(record), "identifiers": tuple(sorted(identifiers[key]))})
        for key, record in sorted(latest.items()) if record.source in active
    ]
    works = []
    titles = defaultdict(list)
    totals = defaultdict(Counter)
    source_overlap = Counter()
    active_links = sorted((link for link in links if link["observed_at"] <= as_of),
                          key=lambda link: (link["observed_at"], link["left"], link["right"],
                                            link["evidence_url"]))
    for members in _group(records, [(link["left"], link["right"]) for link in active_links]):
        dated = [r for r in members if r.event_date and r.date_precision == "day"]
        if not dated:
            continue
        event = min(dated, key=lambda r: (r.event_date, r.source, r.source_id))
        if not start.isoformat() <= event.event_date <= end.isoformat():
            continue
        ids = sorted(set().union(*(_family_ids(r) for r in members)))
        versions = sorted(members, key=lambda r: (r.source, r.source_id))
        work_id = ids[0]
        period = "recent" if event.event_date >= split.isoformat() else "previous"
        totals[event.field][period] += 1
        source_overlap["+".join(sorted({record.source for record in members}))] += 1
        works.append({
            "id": work_id, "title": event.title, "field": event.field,
            "event_date": event.event_date, "period": period, "identifiers": ids,
            "evidence": [{**asdict(r), "first_observed_at": first_seen[(r.source, r.source_id)]}
                         for r in versions],
        })
        titles[_title_key(event.title)].append(work_id)

    return {
        "as_of": as_of, "start": start.isoformat(), "recent_start": split.isoformat(),
        "end": end.isoformat(), "status": "ready" if active else "collection_gap",
        "active_sources": active, "confirmed_links": active_links,
        "coverage": coverage,
        "source_overlap": dict(sorted(source_overlap.items())),
        "field_totals": {field: {"previous": periods["previous"], "recent": periods["recent"]}
                         for field, periods in sorted(totals.items())},
        "works": sorted(works, key=lambda work: work["id"]),
        "review_candidates": [
            {"reason": "same_normalized_title", "work_ids": sorted(set(ids))}
            for _, ids in sorted(titles.items()) if len(set(ids)) > 1
        ],
    }


def normalize_press_releases(rows):
    """Prepare the science-scope EurekAlert! JSONL export for historical evaluation."""
    seen_ids, seen_titles, seen_urls = set(), set(), set()
    for row in rows:
        release_date = date_value(row.get("date") or row.get("post_time"))
        release_id = str(row.get("euid") or "")
        title = clean(row.get("title"))
        kind = (row.get("type") or "").strip().casefold()
        if (not release_date or release_date < "2001-01-01" or not release_id or not title
                or kind not in {"", "peer-reviewed publication", "reports and proceedings"}):
            continue
        title_key = (release_date, title.casefold())
        url = web_url(row.get("link") or row.get("eurekalert_link"))
        if release_id in seen_ids or title_key in seen_titles or (url and url in seen_urls):
            continue
        seen_ids.add(release_id)
        seen_titles.add(title_key)
        if url:
            seen_urls.add(url)
        yield {
            "source": "eurekalert", "source_id": release_id, "kind": "press_release",
            "title": title, "summary": clean(row.get("description")), "posted_on": release_date,
            "subjects": row.get("subjects") or [], "institution": clean(row.get("institution")),
            "url": url,
            "related_doi": doi(row.get("doi")),
        }
