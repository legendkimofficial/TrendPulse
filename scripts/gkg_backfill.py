"""Step 11: 30-day backfill of the live en / ko streams, a fresh engine start, ground truth.

  1. slim files for every day from --start to --end (default: today UTC - 30 days .. yesterday) with
     scripts/gkg_streams.py's do_slot (existing slim files and .missing marks are reused; failed
     downloads are retried up to --retries times), one progress line per day
  2. python scripts/gkg_live_update.py --init-start <start> --no-cards, repeated until both streams
     report backlog_slots_left == 0 (each run is capped at 7 days), then one normal run (cards,
     snapshot, status)
  3. python scripts/gkg_ground_truth.py --start <start> --end <today> --eval-start <start + 7 days>
  4. experiments/results/gkg/live/backfill_<today>.json: the actual backfill_start_utc and
     eval start (rules/live_rules_v1.yaml eval_range; the rules file is not edited), articles and
     missing slots per day, time per phase, state file sizes, disk use, run reports.

  python scripts/gkg_backfill.py                      # start = today - 30 days, end = yesterday
  python scripts/gkg_backfill.py --skip-download      # phases 2-4 only
  python scripts/gkg_backfill.py --start 2026-10-31 --end 2026-10-31 --download-only   # one-day check
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import gkg_streams as gs  # noqa: E402

RULES = os.path.join(REPO, "rules", "live_rules_v1.yaml")
EVAL_OFFSET_DAYS = 7          # rules: eval_range.start_utc = backfill_start + 7d


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def dir_bytes(path: str) -> int:
    return gs.dir_bytes(path) if os.path.isdir(path) else 0


def download_day(streams: dict, day: date, base: str, raw_dir: str, workers: int, retries: int) -> dict:
    t0 = time.time()
    slots = list(gs.gd.slots(day, day))
    status = {s: {} for s in streams}
    for attempt in range(retries + 1):
        jobs = [(s, t) for t in slots for s in streams]
        errors = 0
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for s, r in ex.map(lambda j: (j[0], gs.do_slot(streams[j[0]], j[1], base, raw_dir)), jobs):
                if r["status"] != "skipped":
                    r.pop("_extra", None)
                    streams[s].write_log(r)
                if attempt == 0 or r["status"] != "skipped":
                    status[s][r["status"]] = status[s].get(r["status"], 0) + 1
                errors += r["status"] == "error"
        if not errors:
            break
        time.sleep(5)
    d = day.isoformat()
    counts = {s: gs.day_counts(streams[s], d) for s in streams}
    return {"day": d, "seconds": round(time.time() - t0, 1), "status_this_run": status, **counts}


def run(cmd: list[str], log) -> int:
    log(f"$ {' '.join(cmd)}")
    p = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in (p.stdout + p.stderr).splitlines():
        log("  " + line)
    return p.returncode


def newest_report(results: str, before: set) -> str | None:
    new = sorted(set(glob.glob(os.path.join(results, "live_update_*.json"))) - before)
    return new[-1] if new else None


def main() -> int:
    today = datetime.now(timezone.utc).date()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default=(today - timedelta(days=30)).isoformat())
    ap.add_argument("--end", default=(today - timedelta(days=1)).isoformat())
    ap.add_argument("--out", default=os.path.join("data", "gdelt_live"))
    ap.add_argument("--results", default=os.path.join("experiments", "results", "gkg", "live"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--max-runs", type=int, default=20, help="cap on gkg_live_update.py catch-up runs")
    ap.add_argument("--skip-download", action="store_true")
    ap.add_argument("--skip-truth", action="store_true")
    ap.add_argument("--download-only", action="store_true", help="phase 1 only (no result file); for a one-day check")
    args = ap.parse_args()
    os.chdir(REPO)
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    eval_start = start + timedelta(days=EVAL_OFFSET_DAYS)
    py = sys.executable
    t_all = time.time()
    lines: list[str] = []

    def log(msg: str) -> None:
        print(msg, flush=True)
        lines.append(msg)

    report = {"command": " ".join([os.path.basename(py)] + sys.argv), "run_at_utc": now_utc(),
              "rules": {"file": "rules/live_rules_v1.yaml", "sha256": sha256(RULES),
                        "backfill_start_utc": start.isoformat(), "eval_start_utc": eval_start.isoformat(),
                        "eval_start_rule": "backfill_start + 7d (eval_range.start_utc)",
                        "note": "actual values for eval_range; the rules file itself is not edited"},
              "range": {"download": [start.isoformat(), end.isoformat()], "today_utc": today.isoformat()},
              "phases": {}}

    # 1. download
    if not args.skip_download:
        t0 = time.time()
        base = gs.gd.BASE_URL.rstrip("/") + "/"
        raw_dir = os.path.join(args.out, "_raw")
        os.makedirs(raw_dir, exist_ok=True)
        streams = {s: gs.Stream(s, args.out) for s in gs.STREAMS}
        days = []
        try:
            d = start
            while d <= end:
                r = download_day(streams, d, base, raw_dir, args.workers, args.retries)
                days.append(r)
                en, ko = r["en"], r["ko"]
                errs = sum(v.get("error", 0) for v in r["status_this_run"].values())
                log(f"[day] {r['day']}  en {en['articles']:>8,} art, missing {en['missing_404']}+{en['not_done']}"
                    f"  | ko {ko['articles']:>6,} art, missing {ko['missing_404']}+{ko['not_done']}"
                    f"  | {r['seconds']:6.1f} s" + (f"  errors {errs}" if errs else "")
                    + f"  ({len(days)}/{(end - start).days + 1})")
                d += timedelta(days=1)
        finally:
            for s in streams.values():
                s.close()
        report["phases"]["download"] = {"seconds": round(time.time() - t0, 1),
                                        "raw_left_undeleted": os.listdir(raw_dir)}
        report["per_day"] = days
        report["totals"] = {s: {"articles": sum(x[s]["articles"] for x in days),
                                "missing_404": sum(x[s]["missing_404"] for x in days),
                                "not_done": sum(x[s]["not_done"] for x in days)} for s in gs.STREAMS}

    if args.download_only:
        return 0

    # 2. engine from scratch, catch up in 7-day runs
    t0 = time.time()
    upd = [py, os.path.join("scripts", "gkg_live_update.py"), "--init-start", start.isoformat()]
    runs = []
    for i in range(args.max_runs):
        before = set(glob.glob(os.path.join(args.results, "live_update_*.json")))
        t1 = time.time()
        code = run(upd + ["--no-cards"], log)
        path = newest_report(args.results, before)
        rep = json.load(open(path, encoding="utf-8")) if path else {}
        left = {s: r.get("backlog_slots_left") for s, r in rep.get("streams", {}).items()}
        runs.append({"run": i + 1, "exit": code, "report": path and path.replace(os.sep, "/"), "backlog_left": left,
                     "last_slot": {s: r.get("last_slot") for s, r in rep.get("streams", {}).items()},
                     "articles_fed": {s: r.get("articles_fed") for s, r in rep.get("streams", {}).items()},
                     "seconds": round(time.time() - t1, 1)})
        log(f"[engine] run {i + 1}: exit {code}, backlog left {left}, {runs[-1]['seconds']} s")
        if code not in (0, 1) or not left:
            break
        if all(v == 0 for v in left.values()) and code == 0:
            break
    before = set(glob.glob(os.path.join(args.results, "live_update_*.json")))
    code = run(upd, log)                      # final run: cards.json, snapshot.json, status.json
    final = newest_report(args.results, before)
    runs.append({"run": "final (cards)", "exit": code, "report": final and final.replace(os.sep, "/")})
    report["phases"]["engine"] = {"seconds": round(time.time() - t0, 1), "runs": runs}
    if final:
        rep = json.load(open(final, encoding="utf-8"))
        report["engine_after"] = {s: {k: r.get(k) for k in ("last_slot", "engine_articles_total",
                                                             "engine_snapshots_total", "state_bytes",
                                                             "backlog_slots_left")}
                                  for s, r in rep.get("streams", {}).items()}
        report["engine_after"]["cards"] = rep.get("cards")

    # 3. ground truth for backfill start .. today
    if not args.skip_truth:
        t0 = time.time()
        code = run([py, os.path.join("scripts", "gkg_ground_truth.py"), "--start", start.isoformat(),
                    "--end", today.isoformat(), "--eval-start", eval_start.isoformat()], log)
        path = os.path.join(args.results, f"ground_truth_{start.isoformat()}_{today.isoformat()}.json")
        gt = {"exit": code, "seconds": round(time.time() - t0, 1),
              "result": path.replace(os.sep, "/") if os.path.exists(path) else None}
        if os.path.exists(path):
            g = json.load(open(path, encoding="utf-8"))
            gt["sha256"] = sha256(path)
            gt["counts"] = g.get("counts")
            gt["eval_start_utc"] = g.get("eval_start_utc")
            gt["events"] = len(g.get("events", []))
            gt["excluded"] = len(g.get("excluded", []))
        report["phases"]["ground_truth"] = gt

    # 4. sizes
    out = args.out
    report["state_files"] = {os.path.basename(p): os.path.getsize(p)
                             for p in sorted(glob.glob(os.path.join(out, "state", "*.pkl")))}
    usage = shutil.disk_usage(os.path.abspath(out))
    report["disk"] = {"data_gdelt_live_bytes": dir_bytes(out),
                      "parts_bytes": {n: dir_bytes(os.path.join(out, n)) if os.path.isdir(os.path.join(out, n))
                                      else os.path.getsize(os.path.join(out, n)) for n in sorted(os.listdir(out))},
                      "slim_bytes": {s: dir_bytes(os.path.join(out, s, "slim")) for s in gs.STREAMS},
                      "drive_total_bytes": usage.total, "drive_free_bytes": usage.free}
    report["seconds_total"] = round(time.time() - t_all, 1)
    os.makedirs(args.results, exist_ok=True)
    path = os.path.join(args.results, f"backfill_{today.isoformat()}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    log(f"saved {path}  ({report['seconds_total']} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
