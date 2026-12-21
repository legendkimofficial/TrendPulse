"""Quality reporting and field-normalized research signals for a fixed snapshot."""

from collections import defaultdict
from datetime import date
from hashlib import sha256
from math import isfinite
import json
import re
import unicodedata

from trendpulse.text import STOPWORDS, normalize_token

from .data import SOURCES, date_value

_SCIENCE_STOPWORDS = STOPWORDS | frozenset({
    "analysis", "approach", "based", "evidence", "findings", "method", "paper",
    "properties", "results", "study", "studies", "towards",
})
_SHORT_TERMS = {"ai", "ml", "uv", "ph"}
_WORD = re.compile(r"[^\W_]+(?:[-'][^\W_]+)*|[^\s]", re.UNICODE)
_HYPHENS = str.maketrans({"‐": "-", "‑": "-", "–": "-", "−": "-", "’": "'"})
_COMPOUND_ALIASES = {"li ion": "li-ion", "solid state": "solid-state"}
_FOCUS_FIELDS = ("materials-science", "chemistry", "environmental-science")


def title_terms(title: str) -> set[str]:
    """Extract title unigrams and adjacent bigrams without crossing separators."""
    text = unicodedata.normalize("NFKC", title).casefold().translate(_HYPHENS)
    for original, canonical in _COMPOUND_ALIASES.items():
        text = re.sub(rf"(?<!\w){original}(?!\w)", canonical, text)
    terms = set()
    previous = None
    for raw in _WORD.findall(text):
        token = normalize_token(raw)
        if (not any(character.isalpha() for character in token) or
                (len(token) < 3 and token not in _SHORT_TERMS) or token in _SCIENCE_STOPWORDS):
            previous = None
            continue
        terms.add(token)
        if previous and previous != token:
            terms.add(f"{previous} {token}")
        previous = token
    return terms


def snapshot_id(snapshot: dict) -> str:
    payload = {key: value for key, value in snapshot.items() if key != "snapshot_id"}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + sha256(encoded.encode("utf-8")).hexdigest()


def _quality_counts(records: list[dict]) -> dict:
    count = len(records)
    checks = {
        "day_precision": sum(bool(date_value(r["event_date"]) and r["date_precision"] == "day")
                             for r in records),
        "abstract": sum(bool(r["abstract"].strip()) for r in records),
        "source_url": sum(bool(r["url"]) for r in records),
    }
    return {
        "normalized_records": count,
        **{name: {"count": present, "rate": present / count if count else None}
           for name, present in checks.items()},
    }


def _field_record_counts(records: list[dict], works: list[dict], source: str) -> dict:
    by_field = defaultdict(list)
    for row in records:
        by_field[row["field"]].append(row)
    result = {field: _quality_counts(rows) for field, rows in sorted(by_field.items())}

    # Use the snapshot field for the numerator and denominator after deduplication.
    # Keep the normalized record's original field counts separately if they differ.
    for work in works:
        evidence = [row for row in work["evidence"] if row["source"] == source]
        if not evidence:
            continue
        row = result.setdefault(work["field"], _quality_counts([]))
        row["eligible_source_records"] = row.get("eligible_source_records", 0) + len(evidence)
        row["unique_works"] = row.get("unique_works", 0) + 1
        if len(evidence) == len(work["evidence"]):
            row["exclusive_works"] = row.get("exclusive_works", 0) + 1
    for row in result.values():
        row.setdefault("eligible_source_records", 0)
        row.setdefault("unique_works", 0)
        row.setdefault("exclusive_works", 0)
    return dict(sorted(result.items()))


def _partial_overlap(batches: list[dict], snapshot: dict) -> dict | None:
    """Look for a shared identifier in fetched pages, independently of eligibility."""
    by_identifier = defaultdict(dict)
    for batch in batches:
        if (batch["observed_at"] > snapshot["as_of"] or batch["start"] > snapshot["end"]
                or batch["end"] < snapshot["start"]):
            continue
        for record in batch["records"]:
            if (record["event_date"] and
                    not snapshot["start"] <= record["event_date"] <= snapshot["end"]):
                continue
            source = record["source"]
            for identifier in record["identifiers"]:
                by_identifier[identifier][(source, record["source_id"])] = {
                    "source": source, "source_id": record["source_id"], "url": record["url"]
                }
    for identifier, rows in sorted(by_identifier.items()):
        if len({source for source, _ in rows}) > 1:
            return {"identifiers": [identifier], "before": len(rows), "after": 1,
                    "evidence": [record for _, record in sorted(rows.items())]}
    return None


def quality_report(batches: list[dict], snapshot: dict) -> dict:
    start, end = date.fromisoformat(snapshot["start"]), date.fromisoformat(snapshot["end"])
    by_source = {}
    works = snapshot["works"]
    overlap_example = None
    eligible_sources = set(snapshot["active_sources"])

    for source in SOURCES:
        attempts = sorted(
            (batch for batch in batches
             if batch["source"] == source and batch["observed_at"] <= snapshot["as_of"]
             and batch["start"] <= snapshot["end"] and batch["end"] >= snapshot["start"]),
            key=lambda batch: batch["observed_at"],
        )
        status = snapshot["coverage"][source]["status"]
        # Repeated overlapping runs are retained in attempts. Field rates use
        # the latest record per source ID from complete overlapping batches.
        complete = [batch for batch in attempts if batch["status"] == "complete"]
        selected = complete if complete else attempts
        latest = {record["source_id"]: record for batch in selected for record in batch["records"]}
        records = list(latest.values())
        fields = _field_record_counts(records, works, source)
        report_attempts = [{key: value for key, value in batch.items() if key != "records"}
                           for batch in attempts]
        by_source[source] = {
            "status": status, "included": source in eligible_sources,
            "excluded_reason": None if source in eligible_sources else status,
            "detail_scope": "complete_batches" if complete else "partial_records_only",
            "attempts": report_attempts,
            **_quality_counts(records),
            "eligible_source_records": sum(field["eligible_source_records"] for field in fields.values()),
            "unique_works": sum(field["unique_works"] for field in fields.values()),
            "exclusive_works": sum(field["exclusive_works"] for field in fields.values()),
            "missing_days": snapshot["coverage"][source]["missing_days"],
            "fields": fields,
        }

    for work in works:
        evidence = work["evidence"]
        if len({record["source"] for record in evidence}) > 1:
            overlap_example = {"work_id": work["id"], "title": work["title"],
                               "before": len(evidence), "after": 1,
                               "identifiers": work["identifiers"],
                               "evidence": [{key: row[key] for key in
                                             ("source", "source_id", "identifiers", "url")}
                                            for row in evidence]}
            break
    openalex = by_source["openalex"]
    can_compare_openalex = openalex["included"] and len(eligible_sources) > 1
    return {
        "snapshot_id": snapshot.get("snapshot_id") or snapshot_id(snapshot),
        "as_of": snapshot["as_of"], "window": {"start": str(start), "end": str(end)},
        "sources": by_source, "cross_source_example": overlap_example,
        "partial_exact_overlap_example": _partial_overlap(batches, snapshot)
        if overlap_example is None else None,
        "totals": {"eligible_source_records": sum(len(work["evidence"]) for work in works),
                   "unique_works": len(works)},
        "openalex_exclusive_by_field": {
            field: openalex["fields"].get(field, {}).get("exclusive_works", 0)
            if can_compare_openalex else None for field in _FOCUS_FIELDS
        },
        "openalex_comparison_sources": sorted(eligible_sources - {"openalex"})
        if can_compare_openalex else [],
    }


def rank_surges(snapshot: dict, short: float = 3, long: float = 7,
                minimum: int = 3, top: int = 10) -> dict:
    if not (isfinite(short) and isfinite(long) and 0 < short < long):
        raise ValueError("Half-lives must be finite and satisfy 0 < short < long.")
    if minimum < 1 or top < 1:
        raise ValueError("Minimum evidence and ranking limit must be positive.")

    key = snapshot.get("snapshot_id") or snapshot_id(snapshot)
    context = {"snapshot_id": key, "as_of": snapshot["as_of"],
               "sources": snapshot["active_sources"]}
    end = date.fromisoformat(snapshot["end"])
    result = {**context, "start": snapshot["start"], "end": snapshot["end"],
              "recent_start": snapshot["recent_start"], "status": snapshot["status"],
              "config": {"short_half_life_days": short, "long_half_life_days": long,
                         "min_recent_works": minimum, "ranking_limit": top,
                         "age_reference_utc_date": end.isoformat()},
              "fields": {}}
    if snapshot["status"] != "ready":
        return result
    by_field = defaultdict(list)
    for work in snapshot["works"]:
        by_field[work["field"]].append(work)
    if not by_field:
        result["status"] = ("no_results" if all(snapshot["coverage"][source]["status"] == "no_results"
                                               for source in snapshot["active_sources"])
                            else "insufficient_sample")
        return result

    for field, works in sorted(by_field.items()):
        result["fields"][field] = _rank_field(works, end, short, long, minimum, top,
                                              {**context, "field": field})
    statuses = {field["status"] for field in result["fields"].values()}
    if statuses == {"insufficient_sample"}:
        result["status"] = "insufficient_sample"
    elif "ready" not in statuses:
        result["status"] = "no_surge"
    return result


def _rank_field(works, end, short, long, minimum, top, context):
    previous = recent = 0
    short_total = long_total = 0.0
    terms = defaultdict(list)
    for work in works:
        age = (end - date.fromisoformat(work["event_date"])).days
        is_recent = age < 7
        recent += is_recent
        previous += not is_recent
        weights = (2 ** (-age / short), 2 ** (-age / long))
        short_total += weights[0]
        long_total += weights[1]
        for term in title_terms(work["title"]):
            terms[term].append((work, is_recent, *weights))

    totals = {"previous": previous, "recent": recent}
    empty_ranks = {"recent_count": [], "weekly_share_change": [], "decayed_surge": []}
    if not previous or recent < minimum:
        return {"status": "insufficient_sample", "period_totals": totals,
                "rankings": empty_ranks, "candidates": []}

    candidates = []
    for term, mentions in sorted(terms.items()):
        recent_hits = sum(is_recent for _, is_recent, _, _ in mentions)
        previous_hits = len(mentions) - recent_hits
        short_share = sum(weight for _, _, weight, _ in mentions) / short_total
        long_share = sum(weight for _, _, _, weight in mentions) / long_total
        change = round((short_share - long_share) * 100, 12)
        status = ("insufficient_evidence" if recent_hits < minimum else
                  "rising" if change > 0 else "not_rising")
        candidates.append({
            **context, "term": term, "status": status,
            "short_share": short_share, "long_share": long_share, "change_pp": change,
            "weekly_share_change_pp": round((recent_hits / recent - previous_hits / previous) * 100, 12),
            "previous": {"mentions": previous_hits, "total": previous},
            "recent": {"mentions": recent_hits, "total": recent},
        })

    def ranking(rows, metric):
        return [row["term"] for row in sorted(rows, key=lambda row: (-metric(row), row["term"]))[:top]]

    rising = [row for row in candidates if row["status"] == "rising"]
    ranks = {
        "recent_count": ranking([row for row in candidates if row["recent"]["mentions"]],
                                lambda row: row["recent"]["mentions"]),
        "weekly_share_change": ranking(candidates, lambda row: row["weekly_share_change_pp"]),
        "decayed_surge": ranking(rising, lambda row: row["change_pp"]),
    }
    status = "ready" if rising else "no_surge"
    ranked_terms = {term for ranking_terms in ranks.values() for term in ranking_terms}
    published = [row for row in candidates if row["term"] in ranked_terms]
    for row in published:
        row["evidence"] = _evidence(terms[row["term"]])
    return {"status": status, "period_totals": totals,
            "weighted_denominators": {"short": short_total, "long": long_total},
            "rankings": ranks, "evaluated_terms": len(candidates), "candidates": published}


def _evidence(mentions):
    evidence = []
    for work, is_recent, _, _ in sorted(mentions, key=lambda mention: mention[0]["id"]):
        evidence.append({
            "work_id": work["id"], "event_date": work["event_date"],
            "period": "recent" if is_recent else "previous",
            "records": [{"source": row["source"], "source_id": row["source_id"],
                         "url": row["url"]} for row in work["evidence"]],
        })
    return evidence


def quality_markdown(report: dict) -> str:
    """Human-readable coverage tables derived from the same quality payload."""
    window = report["window"]
    lines = [
        "# Science collection quality", "",
        f"Window {window['start']} to {window['end']} (UTC). Cutoff {report['as_of']}.",
        "", f"Snapshot ID `{report['snapshot_id']}`.", "",
        "| Source | Status | Reported hits | Received | Normalized | Eligible records | "
        "Distinct works | Exclusive works | Missing days |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for source, entry in report["sources"].items():
        attempts = entry["attempts"]
        expected = [run["reported_total"] for run in attempts if run.get("reported_total") is not None]
        hits = str(expected[-1]) if expected else "Unavailable"
        received = sum(run.get("scanned", 0) for run in attempts)
        lines.append(
            f"| {source} | {entry['status']} | {hits} | {received} | {entry['normalized_records']} | "
            f"{entry['eligible_source_records']} | {entry['unique_works']} | "
            f"{entry['exclusive_works']} | {len(entry['missing_days'])} |"
        )
    lines.extend([
        "", "## Metadata by source and field", "",
        "| Source | Field | Normalized | Day-precision date | Abstract | Source URL | "
        "Eligible records | Distinct works | Exclusive works |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ])

    def percentage(ratio):
        return "Unavailable" if ratio is None else f"{ratio:.1%}"

    for source, entry in report["sources"].items():
        for field, row in [("all", entry), *entry["fields"].items()]:
            lines.append(
                f"| {source} | {field} | {row['normalized_records']} | "
                f"{percentage(row['day_precision']['rate'])} | "
                f"{percentage(row['abstract']['rate'])} | "
                f"{percentage(row['source_url']['rate'])} | {row['eligible_source_records']} | "
                f"{row['unique_works']} | {row['exclusive_works']} |"
            )
    lines.extend(["", "## OpenAlex coverage after cross-source deduplication", "",
                  "| Field | OpenAlex-exclusive works |", "|---|---:|"])
    for field, count in report["openalex_exclusive_by_field"].items():
        lines.append(f"| {field} | {count if count is not None else 'Unavailable'} |")
    lines.extend(["", "Reported hits refers to the last attempt with a provider total. Received sums "
                  "the rows from all attempts. Rates describe normalized records. Per-field raw hit "
                  "counts are unavailable because the source queries do not return a field breakdown. "
                  "OpenAlex-exclusive works are assessed against the other fully covered sources.",
                  "", "See `quality.json` for attempt timestamps, failure details, exact missing "
                  "dates, and a cross-source duplicate example when available.", ""])
    return "\n".join(lines)
