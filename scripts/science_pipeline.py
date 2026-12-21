"""Collect recent science metadata and build a fixed two-week snapshot."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import date, datetime, timezone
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from trendpulse.science_data import (ATOM, SOURCES, build_snapshot, parse_arxiv,
                                     normalize_press_releases, parse_europe_pmc, parse_openalex)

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


def fetch(url: str, params: dict) -> bytes:
    request = Request(f"{url}?{urlencode(params)}",
                      headers={"User-Agent": "TrendPulse-Science/1.0"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                return response.read()
        except HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise RuntimeError(f"HTTP {exc.code} from {url}") from None
            delay = exc.headers.get("Retry-After", "")
            time.sleep(min(60, int(delay)) if delay.isdecimal() else 3 * (attempt + 1))
        except (URLError, TimeoutError):
            if attempt == 2:
                raise RuntimeError(f"Network timeout or connection error from {url}") from None
            time.sleep(3 * (attempt + 1))
    raise AssertionError("request loop exhausted")


def arxiv_pages(start: date, end: date, max_pages: int):
    query = (f"submittedDate:[{start:%Y%m%d}0000 TO {end:%Y%m%d}2359] "
             "AND (cat:astro-ph.* OR cat:cond-mat.* OR cat:cs.* OR cat:eess.* OR "
             "cat:gr-qc OR cat:hep-* OR cat:math.* OR cat:math-ph OR cat:nlin.* OR "
             "cat:nucl-* OR cat:physics.* OR cat:q-bio.* OR cat:quant-ph OR cat:stat.*)")
    size = 200
    offset = 0
    for page in range(max_pages):
        if page:
            time.sleep(3)
        body = ET.fromstring(fetch(ARXIV_URL, {"search_query": query, "start": offset,
                                              "max_results": size, "sortBy": "submittedDate",
                                              "sortOrder": "ascending"}))
        total = int(body.findtext(TOTAL, ""))
        entries = body.findall(ATOM + "entry")
        if any("arxiv.org/api/errors" in entry.findtext(ATOM + "id", "") for entry in entries):
            raise ValueError("arXiv returned an API error")
        yield entries
        offset += len(entries)
        if offset >= total:
            return
        if not entries:
            raise ValueError("arXiv returned an empty page before the reported total")
    raise ValueError("arXiv page limit reached before retrieval completed")


def cursor_pages(source: str, start: date, end: date, max_pages: int):
    if source == "europe_pmc":
        url, cursor_key = EUROPE_PMC_URL, "cursorMark"
        params = {"query": f"FIRST_PDATE:[{start} TO {end}] AND (SRC:MED OR SRC:PPR)",
                  "format": "json", "resultType": "core", "pageSize": 200}
    else:
        url, cursor_key = OPENALEX_URL, "cursor"
        params = {
            "filter": f"from_publication_date:{start},to_publication_date:{end},"
                      "primary_topic.domain.id:1|3|4,type:article|preprint,is_retracted:false",
            "per_page": 200,
            "select": "id,doi,title,publication_date,publication_date_precision,primary_topic,"
                      "abstract_inverted_index,primary_location,locations,type,is_retracted",
        }
        if key := os.environ.get("OPENALEX_API_KEY"):
            params["api_key"] = key
    cursor = "*"
    seen = set()
    read = 0
    for _ in range(max_pages):
        seen.add(cursor)
        payload = json.loads(fetch(url, {**params, cursor_key: cursor}))
        if source == "europe_pmc":
            total, rows = payload["hitCount"], payload["resultList"]["result"]
            next_cursor = payload.get("nextCursorMark")
        else:
            total, rows = payload["meta"]["count"], payload["results"]
            next_cursor = payload["meta"].get("next_cursor")
        yield rows
        read += len(rows)
        if read >= total:
            return
        if not rows or not next_cursor or next_cursor in seen:
            raise ValueError(f"{source} pagination ended before the reported total")
        cursor = next_cursor
    raise ValueError(f"{source} page limit reached before retrieval completed")


def collect(source: str, start: date, end: date, max_pages: int) -> dict:
    parsers = {"arxiv": parse_arxiv, "europe_pmc": parse_europe_pmc, "openalex": parse_openalex}
    pages = (arxiv_pages(start, end, max_pages) if source == "arxiv"
             else cursor_pages(source, start, end, max_pages))
    records = {}
    scanned = discarded = 0
    try:
        for page in pages:
            for raw in page:
                scanned += 1
                record = parsers[source](raw, "")
                if record is None:
                    discarded += 1
                    continue
                records[record.source_id] = asdict(record)
        status, error = "complete", None
    except (RuntimeError, ValueError, KeyError, TypeError, ET.ParseError) as exc:
        status, error = "incomplete", str(exc)
    return {
        "source": source, "start": start.isoformat(), "end": end.isoformat(),
        "observed_at": utc_now(), "status": status, "error": error,
        "scanned": scanned, "discarded": discarded, "records": list(records.values()),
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect_args = commands.add_parser("collect")
    collect_args.add_argument("--source", choices=SOURCES, required=True)
    collect_args.add_argument("--start", type=date.fromisoformat, required=True)
    collect_args.add_argument("--end", type=date.fromisoformat, required=True)
    collect_args.add_argument("--max-pages", type=int, default=2000)
    collect_args.add_argument("--output", type=Path, required=True)
    snapshot_args = commands.add_parser("snapshot")
    snapshot_args.add_argument("--end", type=date.fromisoformat, required=True)
    snapshot_args.add_argument("--as-of", required=True)
    snapshot_args.add_argument("--output", type=Path, required=True)
    snapshot_args.add_argument("--links", type=Path, help="Reviewed identifier relationships")
    snapshot_args.add_argument("batches", type=Path, nargs="+")
    archive_args = commands.add_parser("archive")
    archive_args.add_argument("--input", type=Path, required=True)
    archive_args.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists. Choose a new path.")
    try:
        if args.command == "collect":
            if args.start > args.end or args.end >= datetime.now(timezone.utc).date():
                parser.error("Collect an ordered range of completed UTC dates.")
            if args.max_pages < 1:
                parser.error("--max-pages must be positive.")
            result = collect(args.source, args.start, args.end, args.max_pages)
            print(f"{args.source}: {result['status']}, {len(result['records'])} records")
            write_new(args.output, result)
            if result["error"]:
                print(result["error"], file=sys.stderr)
            return 0 if result["status"] == "complete" else 1
        if args.command == "archive":
            opener = gzip.open if args.input.suffix == ".gz" else open
            with opener(args.input, "rt", encoding="utf-8") as source:
                releases = normalize_press_releases(json.loads(line) for line in source if line.strip())
                write_new(args.output, {"signal": "historical_press_releases",
                                        "records": list(releases)})
            return 0
        cutoff = utc_time(args.as_of)
        if args.end >= datetime.fromisoformat(cutoff).date():
            parser.error("The snapshot window must end before the cutoff's UTC date.")
        batches = [json.loads(path.read_text(encoding="utf-8")) for path in args.batches]
        for batch in batches:
            batch["observed_at"] = utc_time(batch["observed_at"])
        links = json.loads(args.links.read_text(encoding="utf-8")) if args.links else []
        for link in links:
            link["observed_at"] = utc_time(link["observed_at"])
            if not all(link[key] for key in ("left", "right", "evidence_url")):
                raise ValueError("Reviewed links require two identifiers and an evidence URL.")
        result = build_snapshot(batches, args.end, cutoff, tuple(links))
        write_new(args.output, result)
        print(f"Snapshot: {result['status']}, {len(result['works'])} research works")
        return 0 if result["status"] == "ready" else 1
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    sys.exit(main())
