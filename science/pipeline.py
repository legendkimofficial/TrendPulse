"""Collect recent science metadata and build a fixed two-week snapshot."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
import os
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

from .analysis import quality_markdown, quality_report, rank_surges, snapshot_id
from .data import (ATOM, SOURCES, build_snapshot, normalize_press_releases,
                   parse_arxiv, parse_europe_pmc, parse_openalex)

ARXIV_URL = "https://export.arxiv.org/api/query"
EUROPE_PMC_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
OPENALEX_URL = "https://api.openalex.org/works"
TOTAL = "{http://a9.com/-/spec/opensearch/1.1/}totalResults"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def utc_time(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")


@dataclass(frozen=True)
class Page:
    total: int
    records: list


def fetch(url: str, params: dict, *, attempts: list[dict], timeout: float) -> bytes:
    request = Request(f"{url}?{urlencode(params)}",
                      headers={"User-Agent": "TrendPulse-Science/1.0"})
    if url == OPENALEX_URL and (key := os.environ.get("OPENALEX_API_KEY")):
        request.add_unredirected_header("Authorization", f"Bearer {key}")
    for attempt in range(1, 4):
        try:
            with urlopen(request, timeout=timeout) as response:
                body = response.read()
            attempts.append({"attempt": attempt, "status": "ok"})
            return body
        except HTTPError as exc:
            detail = {"attempt": attempt, "status": "http_error", "code": exc.code}
            delay = exc.headers.get("Retry-After", "")
            if delay.isdecimal():
                detail["retry_after_seconds"] = int(delay)
            attempts.append(detail)
            if (exc.code not in {429, 500, 502, 503, 504} or attempt == 3
                    or detail.get("retry_after_seconds", 0) > 60):
                raise RuntimeError(f"HTTP {exc.code} from {url}") from None
            time.sleep(detail.get("retry_after_seconds", 3 * attempt))
        except (URLError, TimeoutError, OSError) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            attempts.append({"attempt": attempt, "status": "network_error",
                             "error_type": type(reason).__name__})
            if attempt == 3:
                raise RuntimeError(f"{type(reason).__name__} connecting to {url}") from None
            time.sleep(3 * attempt)
    raise AssertionError("request loop exhausted")


def source_request(source: str, start: date, end: date) -> tuple[str, dict]:
    if source == "arxiv":
        archives = ("astro-ph.*", "cond-mat.*", "cs.*", "eess.*", "gr-qc", "hep-ex",
                    "hep-lat", "hep-ph", "hep-th", "math.*", "math-ph", "nlin.*",
                    "nucl-ex", "nucl-th", "physics.*", "q-bio.*", "quant-ph", "stat.*")
        categories = " OR ".join(f"cat:{archive}" for archive in archives)
        query = f"submittedDate:[{start:%Y%m%d}0000 TO {end:%Y%m%d}2359] AND ({categories})"
        return ARXIV_URL, {"search_query": query, "max_results": 200,
                           "sortBy": "submittedDate", "sortOrder": "ascending"}
    if source == "europe_pmc":
        return EUROPE_PMC_URL, {
            "query": f"FIRST_PDATE:[{start} TO {end}] AND (SRC:MED OR SRC:PPR)",
            "format": "json", "resultType": "core", "pageSize": 200,
        }
    return OPENALEX_URL, {
        "filter": f"from_publication_date:{start},to_publication_date:{end},"
                  "primary_topic.domain.id:1|3|4,type:article|preprint,is_retracted:false",
        "per_page": 200,
        "select": "id,doi,title,publication_date,publication_date_precision,primary_topic,"
                  "abstract_inverted_index,primary_location,locations,type,is_retracted",
    }


def read_pages(source: str, url: str, params: dict, max_pages: int,
               timeout: float, requests: list[dict]):
    expected = None
    offset = 0
    cursor = "*"
    seen = set()
    for number in range(1, max_pages + 1):
        if source == "arxiv" and number > 1:
            time.sleep(3)
        pagination = ({"start": offset} if source == "arxiv" else
                      {"cursorMark" if source == "europe_pmc" else "cursor": cursor})
        details = {"page": number, "offset": offset, "attempts": [], "status": "incomplete"}
        requests.append(details)
        response = fetch(url, {**params, **pagination}, attempts=details["attempts"],
                         timeout=timeout)
        if source == "arxiv":
            body = ET.fromstring(response)
            rows = body.findall(ATOM + "entry")
            if any("arxiv.org/api/errors" in row.findtext(ATOM + "id", "") for row in rows):
                raise ValueError("arXiv returned an API error")
            total = int(body.findtext(TOTAL, ""))
        else:
            payload = json.loads(response)
            if source == "europe_pmc":
                total = payload["hitCount"]
                rows = (payload.get("resultList") or {}).get("result", [])
                next_cursor = payload.get("nextCursorMark")
            else:
                total, rows = payload["meta"]["count"], payload["results"]
                next_cursor = payload["meta"].get("next_cursor")

        details.update(reported_total=total, received=len(rows))
        if expected is None:
            expected = total
        yield Page(total, rows)
        if expected != total:
            raise ValueError(f"{source} reported total changed during pagination")
        offset += len(rows)
        if offset > expected:
            raise ValueError(f"{source} returned more records than its reported total")
        details["status"] = "complete"
        if offset == expected:
            return
        if not rows:
            details["status"] = "incomplete"
            raise ValueError(f"{source} returned an empty page before the reported total")
        if source != "arxiv":
            seen.add(cursor)
            if not next_cursor or next_cursor in seen:
                details["status"] = "incomplete"
                raise ValueError(f"{source} pagination ended before the reported total")
            cursor = next_cursor
    raise ValueError(f"{source} page limit reached before retrieval completed")


def collect(source: str, start: date, end: date, max_pages: int, timeout: float = 30) -> dict:
    parsers = {"arxiv": parse_arxiv, "europe_pmc": parse_europe_pmc, "openalex": parse_openalex}
    url, params = source_request(source, start, end)
    started_at = utc_now()
    requests = []
    records = {}
    expected = None
    scanned = discarded = repeated = 0
    try:
        for page in read_pages(source, url, params, max_pages, timeout, requests):
            if expected is None:
                expected = page.total
            for raw in page.records:
                scanned += 1
                record = parsers[source](raw, "")
                if record is None:
                    discarded += 1
                    continue
                repeated += record.source_id in records
                records[record.source_id] = asdict(record)
        if repeated:
            raise ValueError(f"{source} repeated {repeated} record IDs during pagination")
        status, error = "complete", None
    except (RuntimeError, ValueError, KeyError, TypeError, ET.ParseError) as exc:
        # Provider errors are generated from known messages above. Parser failures
        # can include response fragments, so report their type without the value.
        safe = isinstance(exc, RuntimeError) or (
            type(exc) is ValueError and str(exc).startswith(("arXiv ", source + " "))
        )
        status, error = "incomplete", str(exc) if safe else type(exc).__name__
    return {
        "source": source, "start": start.isoformat(), "end": end.isoformat(),
        "started_at": started_at, "observed_at": utc_now(), "status": status, "error": error,
        "request": {"url": url, "parameters": params, "max_pages": max_pages,
                    "timeout_seconds": timeout},
        "reported_total": expected, "scanned": scanned, "discarded": discarded,
        "normalized_count": len(records), "repeated_record_ids": repeated,
        "pages": requests, "records": list(records.values()),
    }


def write_new(path: Path, payload: dict) -> None:
    """Publish a complete file atomically and preserve existing snapshots."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(payload, output, ensure_ascii=False, sort_keys=True, indent=2)
            output.write("\n")
            output.close()
            os.link(temporary, path)
        finally:
            temporary.unlink()


def _dates(start: date | None, end: date | None) -> tuple[date, date]:
    today = datetime.now(timezone.utc).date()
    end = end or today - timedelta(days=1)
    start = start or end - timedelta(days=13)
    if start > end or end >= today:
        raise ValueError("Select an ordered range of completed UTC dates.")
    return start, end


def _cutoff(end: date, value: str | None) -> str:
    cutoff = utc_time(value) if value else utc_now()
    if end >= datetime.fromisoformat(cutoff).date():
        raise ValueError("The snapshot window must end before the cutoff's UTC date.")
    return cutoff


def _load_batches(paths: list[Path]) -> list[dict]:
    batches = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    for batch in batches:
        batch["observed_at"] = utc_time(batch["observed_at"])
    return batches


def _read_links(path: Path | None) -> tuple[dict, ...]:
    links = json.loads(path.read_text(encoding="utf-8")) if path else []
    for link in links:
        link["observed_at"] = utc_time(link["observed_at"])
        if not all(link[key] for key in ("left", "right", "evidence_url")):
            raise ValueError("Reviewed links require two identifiers and an evidence URL.")
    return tuple(links)


def _snapshot(batches, end, cutoff, links=()):
    result = build_snapshot(batches, end, cutoff, links)
    result["snapshot_id"] = snapshot_id(result)
    return result


def _add_ranking_args(parser):
    parser.add_argument("--short-half-life", type=float, default=3)
    parser.add_argument("--long-half-life", type=float, default=7)
    parser.add_argument("--min-recent-works", type=int, default=3)
    parser.add_argument("--top", type=int, default=10)


def _rank(snapshot, args):
    return rank_surges(snapshot, args.short_half_life, args.long_half_life,
                       args.min_recent_works, args.top)


def _collection_summary(result):
    print(f"{result['source']}: {result['status']}, {len(result['records'])} records")
    if result["error"]:
        print(result["error"], file=sys.stderr)


def _run(args) -> int:
    start, end = _dates(args.start, args.end)
    if (end - start).days != 13:
        raise ValueError("The comparison requires exactly 14 completed UTC days.")
    if args.as_of:
        cutoff = _cutoff(end, args.as_of)
    output_dir = args.output_dir
    # Refuse an existing directory before the first external request.
    output_dir.mkdir(parents=True, exist_ok=False)
    with ThreadPoolExecutor(max_workers=len(SOURCES)) as workers:
        requests = {source: workers.submit(collect, source, start, end,
                                            args.max_pages, args.timeout)
                    for source in SOURCES}
        batches = []
        for source, request in requests.items():
            batch = request.result()
            write_new(output_dir / f"{source}.json", batch)
            _collection_summary(batch)
            batches.append(batch)
    cutoff = cutoff if args.as_of else _cutoff(end, None)
    snapshot = _snapshot(batches, end, cutoff)
    write_new(output_dir / "snapshot.json", snapshot)
    report = quality_report(batches, snapshot)
    write_new(output_dir / "quality.json", report)
    (output_dir / "quality.md").write_text(quality_markdown(report), encoding="utf-8")
    write_new(output_dir / "surges.json", _rank(snapshot, args))
    print(f"Snapshot: {snapshot['status']}, {len(snapshot['works'])} research works")
    return 0 if snapshot["status"] == "ready" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect_args = commands.add_parser("collect")
    collect_args.add_argument("--source", choices=SOURCES, required=True)
    collect_args.add_argument("--output", type=Path, required=True)
    run_args = commands.add_parser("run", help="Collect three sources and write analysis outputs")
    run_args.add_argument("--output-dir", type=Path, required=True)
    run_args.add_argument("--as-of")
    _add_ranking_args(run_args)
    for command in (run_args, collect_args):
        command.add_argument("--start", type=date.fromisoformat)
        command.add_argument("--end", type=date.fromisoformat)
        command.add_argument("--max-pages", type=int, default=2000)
        command.add_argument("--timeout", type=float, default=15)

    snapshot_args = commands.add_parser("snapshot")
    snapshot_args.add_argument("--end", type=date.fromisoformat, required=True)
    snapshot_args.add_argument("--as-of", required=True)
    snapshot_args.add_argument("--output", type=Path, required=True)
    snapshot_args.add_argument("--links", type=Path, help="Reviewed identifier relationships")
    snapshot_args.add_argument("batches", type=Path, nargs="+")
    quality_args = commands.add_parser("quality")
    quality_args.add_argument("--snapshot", type=Path, required=True)
    quality_args.add_argument("--output", type=Path, required=True)
    quality_args.add_argument("batches", type=Path, nargs="+")
    rank_args = commands.add_parser("rank")
    rank_args.add_argument("--snapshot", type=Path, required=True)
    rank_args.add_argument("--output", type=Path, required=True)
    _add_ranking_args(rank_args)
    archive_args = commands.add_parser("archive")
    archive_args.add_argument("--input", type=Path, required=True)
    archive_args.add_argument("--output", type=Path, required=True)

    args = parser.parse_args()
    if hasattr(args, "output") and args.output.exists():
        parser.error("Output already exists. Choose a new path.")
    if args.command in ("run", "collect") and (
        args.max_pages < 1 or not 0 < args.timeout < float("inf")
    ):
        parser.error("--max-pages and --timeout must be positive and finite.")
    try:
        if args.command == "run":
            return _run(args)
        if args.command == "collect":
            start, end = _dates(args.start, args.end)
            result = collect(args.source, start, end, args.max_pages, args.timeout)
            _collection_summary(result)
            write_new(args.output, result)
            return 0 if result["status"] == "complete" else 1
        if args.command == "archive":
            opener = gzip.open if args.input.suffix == ".gz" else open
            with opener(args.input, "rt", encoding="utf-8") as source:
                releases = normalize_press_releases(json.loads(line) for line in source if line.strip())
                write_new(args.output, {"signal": "historical_press_releases",
                                        "records": list(releases)})
            return 0
        if args.command == "snapshot":
            cutoff = _cutoff(args.end, args.as_of)
            result = _snapshot(_load_batches(args.batches), args.end, cutoff, _read_links(args.links))
            write_new(args.output, result)
            print(f"Snapshot: {result['status']}, {len(result['works'])} research works")
            return 0 if result["status"] == "ready" else 1
        snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
        if args.command == "quality":
            write_new(args.output, quality_report(_load_batches(args.batches), snapshot))
        else:
            write_new(args.output, _rank(snapshot, args))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    sys.exit(main())
