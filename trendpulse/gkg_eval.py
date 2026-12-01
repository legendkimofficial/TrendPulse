"""Live evaluation (step 12): L2 coverage gap table, L4 ground-truth pairing, L7 operation, the
post-hoc major-event tables (rules/live_rules_posthoc_v1.yaml) and the human judgment tables
L1 (name matching) and L3 (no Korean coverage). Pure functions over plain data; the I/O is in
scripts/gkg_eval.py.

L2 (rules v1.3, primary): the 4 classes over events whose 7-day Korean window is closed
(surge_time + 7d <= data_end, data_end = end of the last processed ko slot). Events whose window
is still open are counted separately as "진행 중" (with their provisional classes) and left out of
every ratio. Delay median = median gap (hours) of the closed events that have a covered day
(korea_first, 0-6h, 6h-7d). name_unmatched = events with no matched ko key (all are none_within_7d).
The same table is given for disaster / other events, and (post hoc) for major events only:
distinct overseas outlets among the event's articles >= N, N in thresholds_N.
"""
from __future__ import annotations

import csv
import random
import re
import statistics
import urllib.parse
from datetime import datetime, timedelta, timezone

from trendpulse.gkg_gap import CLASSES

H, D = 3600, 86400
KST = timezone(timedelta(hours=9))
POSTHOC_PATH = "rules/live_rules_posthoc_v1.yaml"
CLASS_KO = {"korea_first": "한국 먼저", "0-6h": "6시간 안", "6h-7d": "6시간~7일", "none_within_7d": "7일 안에 없음"}


def load_posthoc(path: str) -> dict:
    """thresholds_N and screen_default_N from the post-hoc rules file (plain text, no YAML library)."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = re.search(r"^\s*thresholds_N:\s*\[([0-9,\s]+)\]", text, re.M)
    d = re.search(r"^\s*screen_default_N:\s*(\d+)", text, re.M)
    st = re.search(r"^status:\s*(\w+)", text, re.M)
    if not m or not d:
        raise ValueError(f"{path}: thresholds_N / screen_default_N not found")
    return {"thresholds": [int(x) for x in m.group(1).split(",") if x.strip()], "default": int(d.group(1)),
            "status": st.group(1) if st else None}


def is_major(row: dict, n: int) -> bool:
    return (row.get("outlets") or 0) >= n


def window_closed(row: dict, data_end: float) -> bool:
    return row["surge_time"] + 7 * D <= data_end


def _median(xs):
    return statistics.median(xs) if xs else None


def l2_table(rows: list[dict], data_end: float) -> dict:
    closed = [r for r in rows if window_closed(r, data_end)]
    open_ = [r for r in rows if not window_closed(r, data_end)]
    n = len(closed)
    counts = {c: sum(r["class"] == c for r in closed) for c in CLASSES}
    gaps = [r["gap_hours"] for r in closed if r["class"] != "none_within_7d" and r.get("gap_hours") is not None]
    return {
        "events": len(rows), "closed": n, "in_progress": len(open_),
        "counts": counts, "ratios": {c: (counts[c] / n if n else None) for c in CLASSES},
        "covered": len(gaps), "delay_median_hours": _median(gaps),
        "delay_median_hours_after_surge": _median([g for g in gaps if g >= 0]),
        "name_unmatched": sum(1 for r in closed if not r["ko_keys"]),
        "in_progress_counts": {c: sum(r["class"] == c for r in open_) for c in CLASSES},
        "in_progress_name_unmatched": sum(1 for r in open_ if not r["ko_keys"]),
    }


def l2_report(rows: list[dict], data_end: float) -> dict:
    return {"all": l2_table(rows, data_end),
            "disaster": l2_table([r for r in rows if r.get("disaster")], data_end),
            "other": l2_table([r for r in rows if not r.get("disaster")], data_end)}


def l2_major(rows: list[dict], data_end: float, thresholds) -> dict:
    return {str(n): {"post_hoc": True, "N": n, **l2_report([r for r in rows if is_major(r, n)], data_end)}
            for n in thresholds}


# --------------------------------------------------------------------------- L4
def l4_summary(pairs: list[dict], truth_end: float | None = None) -> dict:
    """pairs: gkg_truth.match_ground_truth rows. truth_end: data end; events within 48 h of it may
    still be captured later (counted, not removed)."""
    got = [p for p in pairs if p["event_id"]]
    det = [p["detection_delay_hours"] for p in got]
    kd = [p["korean_delay_hours"] for p in got if p["korean_delay_hours"] is not None]
    out = {"n_truth": len(pairs), "captured": len(got), "capture_rate": len(got) / len(pairs) if pairs else None,
           "detection_delay_median_hours": _median(det), "korean_covered": len(kd),
           "korean_delay_median_hours": _median(kd),
           "korean_class_counts": {c: sum(p.get("korean_class") == c for p in got) for c in CLASSES}}
    if truth_end is not None:
        out["truth_within_48h_of_data_end"] = sum(1 for p in pairs if p["occurred"] > truth_end - 48 * H)
    return out


# --------------------------------------------------------------------------- L7
def parse_stamp(s: str) -> float:
    return datetime.strptime(s, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp()


def parse_iso(s: str) -> float:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def parse_bat_log(text: str) -> list[dict]:
    """Runs recorded by run_live_update.bat: start / end lines with the exit code."""
    runs, cur = [], None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("===== start"):
            cur = {"start": line[len("===== start"):].strip(), "exit": None, "lock_busy": False}
            runs.append(cur)
        elif cur is not None and line.startswith("[lock]"):
            cur["lock_busy"] = "another update is running" in line
        elif cur is not None and line.startswith("===== end"):
            m = re.search(r"exit (-?\d+)", line)
            cur["end"] = line[len("===== end"):].split(" exit")[0].strip()
            cur["exit"] = int(m.group(1)) if m else None
            cur = None
    return runs


def run_kind(report: dict) -> str:
    cmd = report.get("command", "")
    if "--init-start" in cmd:
        return "backfill_catch_up"
    return "regular"


def l7_summary(reports: list[dict], bat_runs: list[dict]) -> dict:
    """reports: live_update_*.json contents (sorted by run time)."""
    rows = []
    for r in reports:
        end = parse_iso(r["run_at_utc"]) + (r.get("seconds_total") or 0)
        row = {"run_at_utc": r["run_at_utc"], "kind": run_kind(r), "seconds_total": r.get("seconds_total"),
               "cards_seconds": (r.get("cards") or {}).get("seconds")}
        for s, st in r.get("streams", {}).items():
            last = st.get("last_slot")
            row[s] = {"slots_fed": st.get("slots_fed"), "missing_404": st.get("slots_missing_404"),
                      "stopped": st.get("stopped"), "backlog_left": st.get("backlog_slots_left"),
                      "state_bytes": st.get("state_bytes"), "last_slot": last,
                      "latest_on_server": st.get("latest_on_server"),
                      # publish -> update delay of the newest slot this run fed (slot stamp taken as publish time)
                      "delay_minutes": round((end - parse_stamp(last)) / 60, 1) if last and st.get("slots_fed") else None}
        rows.append(row)
    reg = [r for r in rows if r["kind"] == "regular"]

    def col(stream, field, src):
        return [r[stream][field] for r in src if stream in r and r[stream][field] is not None]

    out = {"runs": len(rows), "regular_runs": len(reg), "backfill_runs": len(rows) - len(reg)}
    for s in ("en", "ko"):
        d = col(s, "delay_minutes", reg)
        out[s] = {"delay_minutes_median": _median(d), "delay_minutes_max": max(d) if d else None, "delay_n": len(d),
                  "missing_404_total": sum(col(s, "missing_404", rows)),
                  "stopped_runs": sum(1 for r in rows if s in r and r[s]["stopped"]),
                  "backlog_left_last": rows[-1][s]["backlog_left"] if rows and s in rows[-1] else None,
                  "state_bytes_last": rows[-1][s]["state_bytes"] if rows and s in rows[-1] else None,
                  "last_slot": rows[-1][s]["last_slot"] if rows and s in rows[-1] else None}
    secs = [r["seconds_total"] for r in reg if r["seconds_total"] is not None]
    out["regular_seconds_median"] = _median(secs)
    out["regular_seconds_max"] = max(secs) if secs else None
    out["catch_up_ok"] = bool(rows) and all(rows[-1].get(s, {}).get("backlog_left") == 0 for s in ("en", "ko"))
    out["bat_runs"] = {"runs": len(bat_runs), "exit_counts": _count(r["exit"] for r in bat_runs),
                       "lock_busy": sum(r["lock_busy"] for r in bat_runs),
                       "unfinished": sum(1 for r in bat_runs if r["exit"] is None)}
    out["table"] = rows
    return out


def recheck_missing(slim_root: str, suffix: str, days: list[str], head) -> dict:
    """Ask the server again for every HHMM.missing slot of the given days. ``head(url) -> HTTP status``.
    A slot marked missing (404 at download time) that is there now arrived late: it is never fed,
    because a .missing mark is final in gkg_live_update.py."""
    import os
    out = {"checked": 0, "now_available": [], "still_404": [], "other": []}
    for day in days:
        d = os.path.join(slim_root, day)
        if not os.path.isdir(d):
            continue
        for n in sorted(x for x in os.listdir(d) if x.endswith(".missing")):
            stamp = day.replace("-", "") + n[:4] + "00"
            code = head(f"http://data.gdeltproject.org/gdeltv2/{stamp}{suffix}")
            out["checked"] += 1
            (out["now_available"] if code == 200 else out["still_404"] if code == 404 else out["other"]).append(
                stamp if code in (200, 404) else f"{stamp}:{code}")
    return out


def _count(xs) -> dict:
    out = {}
    for x in xs:
        out[str(x)] = out.get(str(x), 0) + 1
    return out


# --------------------------------------------------------------------------- judgment tables
def _titles(arts, lo: float, hi: float, n: int = 2) -> list[str]:
    seen, out = set(), []
    for a in sorted(arts, key=lambda a: a[0]):
        if lo <= a[0] <= hi and a[5] and a[5] not in seen:
            seen.add(a[5])
            out.append(a[5])
            if len(out) == n:
                break
    return out


def l1_rows(matches: dict, surge: dict, en_idx: dict, ko_idx: dict, seed: int, n: int = 50) -> list[dict]:
    """Random n matched (ko key -> en key) pairs of the evaluated events, with two representative titles
    each: en = first titles in [surge, surge + 24h]; ko = first titles in [surge - 24h, surge + 7d],
    else the newest two of the ko key."""
    pairs = sorted((m["en"], ko, m["method"]) for ko, m in matches.items() if m.get("en") in surge)
    pick = random.Random(seed).sample(pairs, min(n, len(pairs)))
    rows = []
    for en, ko, method in pick:
        s = surge[en]
        kt = _titles(ko_idx.get(ko, ()), s - D, s + 7 * D)
        if not kt:
            kt = _titles(sorted(ko_idx.get(ko, ()), key=lambda a: -a[0])[:20], float("-inf"), float("inf"))
        et = _titles(en_idx.get(en, ()), s, s + D)
        rows.append({"en_key": en, "ko_key": ko, "방식": method,
                     "en_제목1": et[0] if et else "", "en_제목2": et[1] if len(et) > 1 else "",
                     "ko_제목1": kt[0] if kt else "", "ko_제목2": kt[1] if len(kt) > 1 else "",
                     "판정(같음/다름)": "", "메모": ""})
    return rows


def kst_date(ts: float):
    return datetime.fromtimestamp(ts, KST).date()


def naver_news_url(term: str, surge: float) -> str:
    """Naver news search for "term", period = KST dates of surge - 1 day .. surge + 7 days."""
    a, b = kst_date(surge - D), kst_date(surge + 7 * D)
    q = {"where": "news", "query": f'"{term}"', "sm": "tab_opt", "sort": "0", "pd": "3",
         "ds": a.strftime("%Y.%m.%d"), "de": b.strftime("%Y.%m.%d"),
         "nso": f"so:r,p:from{a:%Y%m%d}to{b:%Y%m%d},a:all"}
    return "https://search.naver.com/search.naver?" + urllib.parse.urlencode(q)


def l3_sample(rows: list[dict], data_end: float, major_n: int, seed: int, n_all: int = 30,
              n_major: int = 20) -> list[tuple[dict, str]]:
    """30 random closed none_within_7d events of all events, then 20 of the major ones (one Random,
    drawn in that order). An event drawn in both samples is listed once with both labels."""
    pop = sorted((r for r in rows if r["class"] == "none_within_7d" and window_closed(r, data_end)),
                 key=lambda r: r["event_id"])
    major = [r for r in pop if is_major(r, major_n)]
    rng = random.Random(seed)
    a = rng.sample(pop, min(n_all, len(pop)))
    b = rng.sample(major, min(n_major, len(major)))
    ids_a, ids_b = {r["event_id"] for r in a}, {r["event_id"] for r in b}
    out = []
    for r in sorted({r["event_id"]: r for r in a + b}.values(), key=lambda r: r["event_id"]):
        lab = ("전체 표본+주요 표본" if r["event_id"] in ids_a and r["event_id"] in ids_b
               else "전체 표본" if r["event_id"] in ids_a else f"주요 표본(N={major_n})")
        out.append((r, lab))
    return out


def l3_rows(sample: list[tuple[dict, str]], terms: dict) -> list[dict]:
    """terms: {first key: korean search term dict (gkg_recheck.KoreanTerms.term)}."""
    out = []
    for r, lab in sample:
        t = terms[r["keys"][0]]
        out.append({"구분": lab, "사건_id": r["event_id"], "키": " | ".join(r["keys"]), "한국어_검색어": t["term"],
                    "surge_날짜(KST)": datetime.fromtimestamp(r["surge_time"], KST).strftime("%Y-%m-%d %H:%M"),
                    "네이버_뉴스_검색": naver_news_url(t["term"], r["surge_time"]),
                    "판정(보도 있음/없음)": "", "메모": ""})
    return out


def write_csv(path: str, rows: list[dict], columns: list[str]) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for r in rows:
            w.writerow(r)
