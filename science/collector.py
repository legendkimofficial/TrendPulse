"""Resume science collection across independent dashboard sessions."""

import argparse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys
import time

from .data import SOURCES
from .pipeline import (
    _dates, _load_batches, _snapshot, collect, quality_markdown,
    quality_report, rank_surges, utc_now, write_new,
)


def missing_ranges(start, end, batches, size):
    covered = set()
    for batch in batches:
        first = max(start, date.fromisoformat(batch["start"]))
        last = min(end, date.fromisoformat(batch["end"]))
        covered.update(first + timedelta(days=i) for i in range((last - first).days + 1))
    day = start
    while day <= end:
        if day in covered:
            day += timedelta(days=1)
            continue
        last = day
        while last < end and (last - day).days + 1 < size:
            following = last + timedelta(days=1)
            if following in covered:
                break
            last = following
        yield day, last
        day = last + timedelta(days=1)


def run_cycle(args):
    start, end = _dates(args.start, args.end)
    if (end - start).days != 13:
        raise ValueError("Expected exactly 14 completed UTC days.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    root = args.output_root
    output = root / f"run-{stamp}"
    cache = root / "completed-batches"
    output.mkdir(parents=True, exist_ok=False)
    imported = _load_batches(args.import_batch)
    cutoff = utc_now()
    for batch in imported:
        if (batch["source"] in SOURCES and batch["status"] == "complete"
                and batch["observed_at"] <= cutoff):
            source = batch["source"]
            first = date.fromisoformat(batch["start"])
            last = date.fromisoformat(batch["end"])
            path = cache / f"{source}-{first}-{last}.json"
            if not path.exists():
                write_new(path, batch)
    batches = []
    for source in args.source or SOURCES:
        saved = _load_batches(sorted(cache.glob(f"{source}-*.json")))
        completed = [batch for batch in saved
                     if batch["source"] == source and batch["status"] == "complete"
                     and batch["observed_at"] <= cutoff
                     and batch["start"] <= str(end) and batch["end"] >= str(start)]
        batches.extend(completed)
        print(f"{source}: comparing {start} through {end}; {len(completed)} reusable batches.",
              flush=True)
        for first, last in missing_ranges(start, end, completed, args.chunk_days):
            name = f"{source}-{first}-{last}.json"
            print(f"{source}: collecting {first} through {last}", flush=True)
            batch = collect(source, first, last, args.max_pages, args.timeout)
            path = cache / name if batch["status"] == "complete" else output / name
            write_new(path, batch)
            batches.append(batch)
            print(f"{source}: {batch['status']}, {len(batch['records'])} records"
                  + (f" ({batch['error']})" if batch["error"] else ""), flush=True)
            if (batch["error"] or "").startswith(("HTTP 401 ", "HTTP 403 ", "HTTP 429 ")):
                break

    snapshot = _snapshot(batches, end, utc_now())
    write_new(output / "snapshot.json", snapshot)
    report = quality_report(batches, snapshot)
    write_new(output / "quality.json", report)
    (output / "quality.md").write_text(quality_markdown(report), encoding="utf-8")
    write_new(output / "surges.json", rank_surges(snapshot))
    print(f"Snapshot: {snapshot['status']}, {len(snapshot['works'])} research works. See {output}.",
          flush=True)
    return 0 if snapshot["status"] == "ready" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--interval-minutes", type=int, default=60)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--source", choices=SOURCES, action="append")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--chunk-days", type=int, default=2)
    parser.add_argument("--max-pages", type=int, default=2000)
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--import-batch", type=Path, action="append", default=[])
    args = parser.parse_args()
    if (min(args.interval_minutes, args.chunk_days, args.max_pages) < 1
            or not 0 < args.timeout < float("inf")):
        parser.error("Intervals, page limits and timeouts must be positive and finite.")
    try:
        while True:
            result = run_cycle(args)
            if args.once:
                return result
            time.sleep(args.interval_minutes * 60)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    sys.exit(main())
