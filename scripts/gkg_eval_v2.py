"""Step 13 (post hoc v2): Korean coverage by place + theme + time, scored against the L3 human judgments.

Rules: rules/live_rules_posthoc_v2.yaml (committed before this was run; parameters used once, unchanged).
  1. theme document frequencies over the en slim articles of 2026-10-31 .. 2026-11-29 (idf corpus)
  2. every ko slim article from the earliest surge - 8 days to the ko data end
  3. L3 scoring: the 47 events of judge/L3_final.csv, with keys and surge times from
     eval_2026-11-30.json (the run the sample came from); v2 verdict = class != none_within_7d;
     confusion matrix, recall and specificity for all rows and for the major sample
  4. L2 with v1 and v2 coverage on the same current events (surge >= 2026-11-07), all and major
     N = 20 / 50 / 100 (rules/live_rules_posthoc_v1.yaml), side by side, labelled 사후 분석

  python scripts/gkg_eval_v2.py
Writes experiments/results/gkg/live/eval_v2_<today>.json, eval_v2_<today>.md and judge/L3_v2_scored.csv.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
from trendpulse import gkg_cards, gkg_eval as E, gkg_gap, gkg_gap_v2 as V  # noqa: E402
from trendpulse.gkg_gap import CLASSES  # noqa: E402
from trendpulse.gkg_live import load_state  # noqa: E402

LIVE = os.path.join("data", "gdelt_live")
RES = os.path.join("experiments", "results", "gkg", "live")
IDF_RANGE = ("2026-10-31", "2026-11-29")
EVAL_JSON = os.path.join(RES, "eval_2026-11-30.json")
L3_FINAL = os.path.join(RES, "judge", "L3_final.csv")
V2_RULES = os.path.join("rules", "live_rules_posthoc_v2.yaml")
V1_POSTHOC = os.path.join("rules", "live_rules_posthoc_v1.yaml")
COVERED, NOT_COVERED = "보도 있음", "보도 없음"


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iso(t):
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def confusion(pairs) -> dict:
    """pairs: [(human, v2)] with values 보도 있음 / 보도 없음."""
    tp = sum(1 for h, v in pairs if h == COVERED and v == COVERED)
    fn = sum(1 for h, v in pairs if h == COVERED and v == NOT_COVERED)
    fp = sum(1 for h, v in pairs if h == NOT_COVERED and v == COVERED)
    tn = sum(1 for h, v in pairs if h == NOT_COVERED and v == NOT_COVERED)
    return {"n": len(pairs), "tp": tp, "fn": fn, "fp": fp, "tn": tn,
            "recall": tp / (tp + fn) if tp + fn else None, "specificity": tn / (tn + fp) if tn + fp else None,
            "accuracy": (tp + tn) / len(pairs) if pairs else None}


def main() -> int:
    os.chdir(REPO)
    t0 = time.time()
    today = datetime.now(timezone.utc).date()
    rules = V.load_rules(V2_RULES)
    gap_rules = gkg_gap.load_rules()
    posthoc = E.load_posthoc(V1_POSTHOC)
    with open(EVAL_JSON, encoding="utf-8") as f:
        ev1 = json.load(f)
    es = datetime.fromisoformat(ev1["range"]["eval_start_utc"]).replace(tzinfo=timezone.utc).timestamp()

    print("[load] engine states")
    (en, _, en_meta), (ko, _, ko_meta) = load_state(os.path.join(LIVE, "state", "en.pkl")), \
        load_state(os.path.join(LIVE, "state", "ko.pkl"))
    en_end = E.parse_stamp(en_meta["last_slot"]) + 900
    ko_end = E.parse_stamp(ko_meta["last_slot"]) + 900
    events = [ev for ev in en.new_events if ev.get("kind") == "first" and ev["t"] >= es]
    prep = gkg_cards.prepare_events(en, ko, LIVE, events, en_end)
    rows, surge, en_idx = prep["rows"], prep["surge"], prep["en_idx"]
    print(f"[events] {len(rows)} current events, {time.time() - t0:.0f} s")

    print(f"[idf] en theme document frequencies {IDF_RANGE[0]} .. {IDF_RANGE[1]}")
    n_docs, df = V.theme_df(os.path.join(LIVE, "en"), *IDF_RANGE)
    print(f"[idf] {n_docs:,} articles, {len(df):,} themes, {time.time() - t0:.0f} s")

    first = min(min(surge[k] for k in r["keys"]) for r in rows)
    ko_from = datetime.fromtimestamp(first - 8 * 86400, timezone.utc).strftime("%Y-%m-%d")
    ko_arts = V.read_ko_articles(os.path.join(LIVE, "ko"), ko_from, iso(ko_end)[:10])
    ko_ts = [a[0] for a in ko_arts]
    slots = gkg_cards.data_slots(os.path.join(LIVE, "ko"), first - 8 * 86400, ko_end)
    print(f"[ko] {len(ko_arts):,} articles from {ko_from}, {len(slots):,} slots with data, {time.time() - t0:.0f} s")

    def v2_of(keys, ko_keys):
        arts = gkg_gap.event_articles(keys, surge, en_idx, gap_rules["url_window_hours"])
        s = min(surge[k] for k in keys)
        sig = V.signature(arts, df, n_docs, rules)
        times, info = V.korean_times(sig, s, ko_arts, ko_keys, rules, ko_ts)
        cov = gkg_gap.coverage(s, times, slots, gap_rules)
        gap = cov["gap_seconds"]
        return {"surge_time": s, "class": cov["class"], "gap_hours": None if gap is None else gap / 3600,
                "first_covered_time": cov["first_covered_time"], "baseline_b": cov["baseline_b"],
                "threshold": cov["threshold"], "bin_counts": cov["bin_counts"], "match": info,
                "signature": {"places": [{"kind": p["kind"], "id": p["id"], "articles": p["articles"]} for p in sig["places"]],
                              "themes": [t["theme"] for t in sig["themes"]], "country_only": sig["country_only"],
                              "articles": sig["articles"]}}

    # L3 scoring (once)
    with open(L3_FINAL, encoding="utf-8-sig") as f:
        judged = list(csv.DictReader(f))
    frozen = {e["event_id"]: e for e in ev1["events"]}
    scored, mismatch = [], []
    for j in judged:
        e = frozen[j["사건_id"]]
        if " | ".join(e["keys"]) != j["키"]:
            mismatch.append(j["사건_id"])
        r = v2_of(e["keys"], e["ko_keys"])
        if iso(r["surge_time"]) != e["surge_time_utc"]:
            mismatch.append(j["사건_id"] + ":surge")
        verdict = NOT_COVERED if r["class"] == "none_within_7d" else COVERED
        scored.append({"구분": j["구분"], "사건_id": j["사건_id"], "키": j["키"], "사람_판정": j["판정(보도 있음/없음)"],
                       "v2_판정": verdict, "v2_분류": r["class"], "v2_지연(h)": "" if r["gap_hours"] is None else round(r["gap_hours"], 1),
                       "맞은_한국기사(v2규칙/v1이름)": f"{r['match']['by_v2_rule']}/{r['match']['by_v1_names']}",
                       "서명_장소": " ; ".join(f"{p['kind']}:{p['id']}" for p in r["signature"]["places"]),
                       "서명_테마": " ; ".join(r["signature"]["themes"]), "_detail": r})
    if mismatch:
        raise SystemExit(f"L3 events do not match eval_2026-11-30.json: {mismatch}")
    major = [s for s in scored if "주요" in s["구분"]]
    score = {"all": confusion([(s["사람_판정"], s["v2_판정"]) for s in scored]),
             "major_sample": confusion([(s["사람_판정"], s["v2_판정"]) for s in major]),
             "v1_baseline_note": "every L3 row is none_within_7d under v1 (the sample was drawn from them)"}
    os.makedirs(os.path.join(RES, "judge"), exist_ok=True)
    cols = [c for c in scored[0] if not c.startswith("_")]
    E.write_csv(os.path.join(RES, "judge", "L3_v2_scored.csv"), [{c: s[c] for c in cols} for s in scored], cols)
    print(f"[L3] all {score['all']}  major {score['major_sample']}")

    # L2 v1 and v2 on the same current events
    rows_v2 = []
    for r in rows:
        x = v2_of(r["keys"], r["ko_keys"])
        rows_v2.append({**r, "class": x["class"], "gap_hours": x["gap_hours"], "v2": x})
    l2 = {"v1": {"all": E.l2_report(rows, ko_end), "major": E.l2_major(rows, ko_end, posthoc["thresholds"])},
          "v2": {"all": E.l2_report(rows_v2, ko_end), "major": E.l2_major(rows_v2, ko_end, posthoc["thresholds"])}}
    moved = {f"{a}->{b}": sum(1 for r, x in zip(rows, rows_v2) if r["class"] == a and x["class"] == b)
             for a in CLASSES for b in CLASSES if a != b}
    out = {
        "post_hoc": True,
        "command": " ".join([os.path.basename(sys.executable)] + sys.argv), "run_at_utc": iso(time.time()),
        "rules": {"v2": V2_RULES, "v2_sha256": sha256(V2_RULES), "v2_params": rules,
                  "v1": "rules/live_rules_v1.yaml", "v1_sha256": sha256("rules/live_rules_v1.yaml"),
                  "major": V1_POSTHOC, "major_sha256": sha256(V1_POSTHOC)},
        "inputs": {"L3_final": {"file": L3_FINAL.replace(os.sep, "/"), "sha256": sha256(L3_FINAL), "rows": len(judged)},
                   "eval_v1": {"file": EVAL_JSON.replace(os.sep, "/"), "sha256": sha256(EVAL_JSON)},
                   "idf_corpus": {"range": IDF_RANGE, "articles": n_docs, "themes": len(df)},
                   "ko_articles": len(ko_arts), "en_data_end_utc": iso(en_end), "ko_data_end_utc": iso(ko_end)},
        "L3_score": score,
        "L3_rows": [{k: v for k, v in s.items() if not k.startswith("_")} | {"detail": s["_detail"]} for s in scored],
        "L2": l2, "class_changes_v1_to_v2": moved,
        "events_v2": [{"event_id": r["event_id"], "keys": r["keys"], "outlets": r.get("outlets"),
                       "v1_class": r0["class"], **r["v2"]} for r0, r in zip(rows, rows_v2)],
        "seconds": round(time.time() - t0, 1),
    }
    base = os.path.join(RES, f"eval_v2_{today}")
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    with open(base + ".md", "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(markdown(out)) + "\n")
    print(f"saved {base}.json, {base}.md, judge/L3_v2_scored.csv in {out['seconds']} s")
    return 0


def pct(x):
    return "–" if x is None else f"{100 * x:.1f}%"


def num(x, d=1):
    return "–" if x is None else f"{x:.{d}f}"


def side_by_side(title: str, a: dict, b: dict) -> list[str]:
    L = [f"#### {title}", "", "| 규칙 | 구분 | 창 닫힘 | 진행 중 | 한국 먼저 | 6시간 안 | 6시간~7일 | 7일 안에 없음 | 지연 중앙값(h) |",
         "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, lab in (("all", "전체"), ("disaster", "재난"), ("other", "기타")):
        for rule, rep in (("v1 이름", a), ("v2 장소+테마 [사후]", b)):
            t = rep[name]
            L.append(f"| {rule} | {lab} | {t['closed']} | {t['in_progress']} | "
                     + " | ".join(f"{t['counts'][c]} ({pct(t['ratios'][c])})" for c in CLASSES)
                     + f" | {num(t['delay_median_hours'])} (n={t['covered']}) |")
    return L + [""]


def markdown(o: dict) -> list[str]:
    s, l2, inp = o["L3_score"], o["L2"], o["inputs"]

    def cm(c, title):
        return [f"#### {title} (n={c['n']})", "", "| 사람 \\ v2 | 보도 있음 | 보도 없음 |", "|---|---:|---:|",
                f"| 보도 있음 | {c['tp']} | {c['fn']} |", f"| 보도 없음 | {c['fp']} | {c['tn']} |", "",
                f"재현율 {pct(c['recall'])} · 특이도 {pct(c['specificity'])} · 정확도 {pct(c['accuracy'])}", ""]
    L = ["# 사후 분석 v2: 장소+테마+시간 한국 보도 판정 (2026-11-30)", "",
         "**사후 분석.** 규칙 rules/live_rules_posthoc_v2.yaml 은 L3 사람 판정을 본 뒤, 채점 전에 커밋했다 (b60a3f6). "
         "파라미터를 바꿔 다시 돌리지 않았다 (1회). 주 결과는 여전히 사전 등록 v1 L2다.", "",
         f"- 명령: `{o['command']}` · {o['run_at_utc']} · {o['seconds']} s",
         f"- 입력: L3_final.csv `{inp['L3_final']['sha256'][:16]}…` ({inp['L3_final']['rows']}행), "
         f"eval_2026-11-30.json `{inp['eval_v1']['sha256'][:16]}…`, v2 규칙 `{o['rules']['v2_sha256'][:16]}…`",
         f"- idf 말뭉치: en {inp['idf_corpus']['range'][0]}~{inp['idf_corpus']['range'][1]} {inp['idf_corpus']['articles']:,}건, "
         f"테마 {inp['idf_corpus']['themes']:,}개 · ko 기사 {inp['ko_articles']:,}건 · 데이터 끝 en {inp['en_data_end_utc']}, ko {inp['ko_data_end_utc']}",
         "", "## L3 사람 판정 대비 채점", "",
         "v1(이름)로는 47건 모두 '7일 안에 없음'이다 (표본이 그 사건에서 뽑혔다). v2 판정 = 분류가 7일 안에 없음이 아니면 '보도 있음'.", ""]
    L += cm(s["all"], "전체 47건") + cm(s["major_sample"], "주요 표본 (주요 표본 + 전체·주요 둘 다)")
    L += ["행별 결과: judge/L3_v2_scored.csv", "", "## L2 v1 대 v2 (같은 데이터, 사후 분석)", "",
          "v1 표는 이번 실행의 데이터로 다시 계산했다 (eval_2026-11-30 이후 늦게 받은 ko 슬롯과 새 사건이 반영돼 그 표와 조금 다를 수 있음).", ""]
    L += side_by_side("전체 사건", l2["v1"]["all"], l2["v2"]["all"])
    for n in l2["v1"]["major"]:
        L += side_by_side(f"[사후 분석] 주요 사건 해외 매체 {n}곳 이상", l2["v1"]["major"][n], l2["v2"]["major"][n])
    ch = {k: v for k, v in o["class_changes_v1_to_v2"].items() if v}
    L += [f"v1 → v2 분류 변화 (창 닫힘·진행 중 모두): {ch}"]
    return L


if __name__ == "__main__":
    sys.exit(main())
