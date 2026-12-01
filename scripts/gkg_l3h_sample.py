"""Step 14: draw the human-only judgment sample judge/L3h.csv (trendpulse/gkg_l3h.py, seed 20261201).

Events, keys, surge times, outlets and window_closed come from the frozen
experiments/results/gkg/live/eval_2026-11-30.json (the run the L3 sample came from, so its event ids
match judge/L3_final.csv). Titles: per-key surge times from the en engine state
(data/gdelt_live/state/en.pkl) and the en slim files -> rules v1.2 event.articles (24 h) ->
gkg_llm.representative_articles, first 3. The event surge time recomputed this way must equal the frozen
one (else the run stops).

  python scripts/gkg_l3h_sample.py
Writes judge/L3h.csv (for the person: no keys, terms, classes or LLM output) and
judge/L3h_sample.json (seed, input hashes, populations, and the drawn events with keys and v1 class,
for scoring later: the person judging should not open it).
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
from trendpulse import gkg_eval as E, gkg_gap, gkg_l3h as L, gkg_truth  # noqa: E402
from trendpulse.gkg_live import load_state  # noqa: E402
from trendpulse.gkg_llm import representative_articles  # noqa: E402

LIVE = os.path.join("data", "gdelt_live")
RES = os.path.join("experiments", "results", "gkg", "live")
EVAL_JSON = os.path.join(RES, "eval_2026-11-30.json")
L3_FINAL = os.path.join(RES, "judge", "L3_final.csv")
POSTHOC = os.path.join("rules", "live_rules_posthoc_v1.yaml")
V3 = os.path.join("rules", "live_rules_posthoc_v3.yaml")


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    import csv
    os.chdir(REPO)
    t0 = time.time()
    with open(EVAL_JSON, encoding="utf-8") as f:
        ev1 = json.load(f)
    with open(L3_FINAL, encoding="utf-8-sig") as f:
        l3_ids = [r["사건_id"] for r in csv.DictReader(f)]
    major_n = E.load_posthoc(POSTHOC)["default"]
    drawn = L.sample(ev1["events"], l3_ids, major_n, L.SEED)

    print("[load] en state (per-key surge times)")
    en, _, _ = load_state(os.path.join(LIVE, "state", "en.pkl"))
    surge = gkg_gap.surge_times(en.new_events)
    keys = sorted({k for e, _ in drawn for k in e["keys"]})
    first = min(L.parse_utc(e["surge_time_utc"]) for e, _ in drawn)
    last = max(L.parse_utc(e["surge_time_utc"]) for e, _ in drawn)
    day = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")  # noqa: E731
    print(f"[slim] {len(keys)} keys, {day(first)} .. {day(last + 86400)}")
    idx = gkg_truth.index_slim_articles(os.path.join(LIVE, "en"), day(first), day(last + 86400), keys)
    titles, bad = {}, []
    for e, _ in drawn:
        if iso(min(surge[k] for k in e["keys"])) != e["surge_time_utc"]:
            bad.append(e["event_id"])
        arts = gkg_gap.event_articles(e["keys"], surge, idx, 24)
        titles[e["event_id"]] = [s["title"] for s in representative_articles(arts, 3)]
    if bad:
        raise SystemExit(f"surge times differ from {EVAL_JSON}: {bad}")
    out_rows = L.rows(drawn, titles)
    E.write_csv(os.path.join(RES, "judge", "L3h.csv"), out_rows, L.COLUMNS)

    pop = [e for e in ev1["events"] if e.get("window_closed") and e["event_id"] not in set(l3_ids)]
    info = {
        "command": " ".join([os.path.basename(sys.executable)] + sys.argv), "run_at_utc": iso(time.time()),
        "seed": L.SEED, "major_N": major_n, "draw": "random.Random(seed): 15 of major (sorted by id), then 15 of others",
        "rules_v3": {"file": V3.replace(os.sep, "/"), "sha256": sha256(V3)},
        "inputs": {"eval": {"file": EVAL_JSON.replace(os.sep, "/"), "sha256": sha256(EVAL_JSON)},
                   "L3_final": {"file": L3_FINAL.replace(os.sep, "/"), "sha256": sha256(L3_FINAL), "rows": len(l3_ids)},
                   "posthoc_v1": {"file": POSTHOC.replace(os.sep, "/"), "sha256": sha256(POSTHOC)}},
        "population": {"closed_not_in_L3": len(pop), "major": sum((e.get("outlets") or 0) >= major_n for e in pop),
                       "others": sum((e.get("outlets") or 0) < major_n for e in pop),
                       "v1_classes": E._count(e["class"] for e in pop)},
        "csv": {"file": "judge/L3h.csv", "sha256": sha256(os.path.join(RES, "judge", "L3h.csv")), "rows": len(out_rows),
                "columns": L.COLUMNS, "note": "no keys, search terms, classes or LLM output; judged by a person on Naver"},
        "events": [{"event_id": e["event_id"], "label": lab, "keys": e["keys"], "surge_time_utc": e["surge_time_utc"],
                    "outlets": e["outlets"], "v1_class": e["class"], "titles": titles[e["event_id"]]} for e, lab in drawn],
        "seconds": round(time.time() - t0, 1),
    }
    with open(os.path.join(RES, "judge", "L3h_sample.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=1)
    print(f"population {info['population']}; drew {len(out_rows)} "
          f"{E._count(r['구분'] for r in out_rows)}; saved judge/L3h.csv, judge/L3h_sample.json in {info['seconds']} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
