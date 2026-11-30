"""Collect ground-truth disaster events for a UTC date range (rules/live_rules_v1.yaml ground_truth).

  USGS   FDSN event query, GeoJSON, eventtype=earthquake, minmagnitude = usgs_magnitude_min
         https://earthquake.usgs.gov/fdsnws/event/1/query
  GDACS  event list API, alert levels gdacs_alert_levels, event types EQ TC FL VO DR WF,
         100 events per page (pagenumber 1, 2, ... until a page has fewer than 100)
         https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH

Raw responses are saved under data/gdelt_live/ground_truth_raw/<start>_<end>/ (git-ignored)
and their sha256 recorded. Events are normalized (trendpulse/gkg_truth.py) and de-duplicated
(a GDACS earthquake within 1 h and 100 km of a USGS event counts once).

GDACS returns every event active in the range, so long events (droughts) can start before it;
occurrence = GDACS fromdate (taken as UTC). Rules v1.3: GDACS droughts (DR) and events that
occurred before the evaluation range start (--eval-start, default --start; the real value is
eval_range.start_utc = backfill start + 7 days) are excluded and listed under "excluded".

  python scripts/gkg_ground_truth.py --start 2026-11-01 --end 2026-11-29
  python scripts/gkg_ground_truth.py --start 2026-11-01 --end 2026-11-29 --eval-start 2026-11-08
Writes experiments/results/gkg/live/ground_truth_<start>_<end>.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.parse
from collections import Counter
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import gdelt_download as gd  # noqa: E402  (fetch: retries, 404 -> None)
from trendpulse import gkg_truth as T  # noqa: E402
from trendpulse.gkg_match import RULES_PATH  # noqa: E402

USGS_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
GDACS_URL = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
GDACS_EVENT_TYPES = "EQ;TC;FL;VO;DR;WF"
GDACS_PAGE = 100


def save_raw(folder: str, name: str, body: bytes, url: str) -> dict:
    path = os.path.join(folder, name)
    with open(path, "wb") as f:
        f.write(body)
    return {"url": url, "file": path.replace(os.sep, "/"), "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True, help="YYYY-MM-DD (UTC), inclusive")
    ap.add_argument("--end", required=True, help="YYYY-MM-DD (UTC), inclusive")
    ap.add_argument("--raw", default=os.path.join("data", "gdelt_live", "ground_truth_raw"))
    ap.add_argument("--results", default=os.path.join("experiments", "results", "gkg", "live"))
    ap.add_argument("--max-pages", type=int, default=50)
    ap.add_argument("--eval-start", help="YYYY-MM-DD (UTC) evaluation range start; default --start")
    args = ap.parse_args()

    rules = T.load_rules()
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    folder = os.path.join(args.raw, f"{args.start}_{args.end}")
    os.makedirs(folder, exist_ok=True)

    usgs_url = USGS_URL + "?" + urllib.parse.urlencode({
        "format": "geojson", "eventtype": "earthquake", "orderby": "time-asc",
        "starttime": f"{start}T00:00:00", "endtime": f"{end}T23:59:59.999",
        "minmagnitude": rules["usgs_magnitude_min"]})
    body = gd.fetch(usgs_url)
    if body is None:
        sys.exit("USGS: 404")
    usgs_src = save_raw(folder, "usgs.geojson", body, usgs_url)
    usgs_json = json.loads(body)
    usgs_src["count"] = len(usgs_json.get("features", []))
    usgs = T.normalize_usgs(usgs_json, rules["usgs_magnitude_min"])

    levels = ";".join(x.capitalize() for x in rules["gdacs_alert_levels"])
    pages, features = [], []
    for n in range(1, args.max_pages + 1):
        url = GDACS_URL + "?" + urllib.parse.urlencode({
            "eventlist": GDACS_EVENT_TYPES, "fromDate": str(start), "toDate": str(end),
            "alertlevel": levels, "pagenumber": n}, safe=";")
        body = gd.fetch(url)
        if not body:                                     # 404 or 204 (no content): no more events
            pages.append({"url": url, "bytes": 0, "sha256": hashlib.sha256(b"").hexdigest(), "count": 0})
            break
        src = save_raw(folder, f"gdacs_p{n}.json", body, url)
        feats = json.loads(body).get("features", [])
        src["count"] = len(feats)
        pages.append(src)
        features.extend(feats)
        if len(feats) < GDACS_PAGE:
            break
    else:
        print(f"WARNING: stopped after {args.max_pages} GDACS pages")
    gdacs = T.normalize_gdacs(features, rules["gdacs_alert_levels"])
    events, merged = T.dedup(usgs, gdacs, rules["dedup_hours"], rules["dedup_km"])
    ev_start = date.fromisoformat(args.eval_start or args.start)
    ev_t = datetime(ev_start.year, ev_start.month, ev_start.day, tzinfo=timezone.utc).timestamp()
    events, excluded = T.apply_exclusions(events, ev_t, rules)

    t0 = datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp()
    t1 = (datetime(end.year, end.month, end.day, tzinfo=timezone.utc) + timedelta(days=1)).timestamp()
    for e in events:
        e["occurred_utc"] = T.iso(e["time"])
        e["occurred_in_range"] = t0 <= e["time"] < t1
    with open(RULES_PATH, "rb") as f:
        rules_sha = hashlib.sha256(f.read()).hexdigest()
    counts = {
        "usgs": len(usgs), "gdacs": len(gdacs),
        "gdacs_by_type_alert": dict(Counter(f"{g['gdacs_type']}/{g['alert_level']}" for g in gdacs)),
        "gdacs_earthquakes_merged_into_usgs": len(merged),
        "excluded": len(excluded),
        "total_after_dedup_and_exclusions": len(events),
        "occurred_in_range": sum(e["occurred_in_range"] for e in events),
        "by_type": dict(Counter(e["type"] for e in events)),
    }
    report = {
        "command": " ".join([os.path.basename(sys.executable)] + sys.argv),
        "run_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "range": [args.start, args.end],
        "rules": {"path": "rules/live_rules_v1.yaml", "sha256": rules_sha,
                  "usgs_magnitude_min": rules["usgs_magnitude_min"], "gdacs_alert_levels": rules["gdacs_alert_levels"],
                  "dedup_hours": rules["dedup_hours"], "dedup_km": rules["dedup_km"],
                  "exclude_gdacs_types": rules["exclude_gdacs_types"]},
        "eval_start_utc": str(ev_start),
        "sources": {"usgs": usgs_src, "gdacs_pages": pages},
        "notes": ["GDACS returns events active in the range; occurrence = fromdate, taken as UTC",
                  "GDACS event types requested: " + GDACS_EVENT_TYPES],
        "counts": counts, "merged": merged, "excluded": excluded, "events": events,
    }
    os.makedirs(args.results, exist_ok=True)
    out = os.path.join(args.results, f"ground_truth_{args.start}_{args.end}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"USGS M>={rules['usgs_magnitude_min']:g}: {len(usgs)}   GDACS {levels}: {len(gdacs)} "
          f"{counts['gdacs_by_type_alert']}   merged GDACS EQ: {len(merged)}")
    print(f"excluded {len(excluded)}: " + "; ".join(f"{x['id']} ({x['reason']})" for x in excluded))
    print(f"total after dedup and exclusions {len(events)} (eval start {ev_start}), by type {counts['by_type']}")
    for e in events:
        print(f"  {e['occurred_utc']}  {e['type']:<17} {e['lat']:8.3f} {e['lon']:9.3f}  "
              f"{'' if e['occurred_in_range'] else '(before range) '}{e['title']}"[:150])
    print(f"saved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
