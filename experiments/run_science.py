"""science-scope experiments (branch science-scope).

    python experiments/run_science.py            # ~5 min, needs both datasets
    python experiments/run_science.py --figures-only

Outputs  experiments/results/science/results.json, summary.md, casestudies.md, figures/*.png

S0  data profile: EurekAlert! vs HuffPost SCIENCE vs HuffPost (all categories):
    size, articles per day by year, weekday volume, most frequent title keywords
S1  the v0.3/v0.4 default pipeline on each stream (per-day decay, 7-day half-life,
    theta = 0.5, phrases on, K = 20): stored keywords and Python bytes (pruned vs
    exact), Top 20 agreement, thin evidence, and how much the Top 20 changes in
    4 weeks (an "evergreen" measure)
S2  case studies: the 31 science events of trendpulse.cases.SCIENCE_EVENTS,
    registered before the science data was opened. Success = an expression in the
    Top 20 (or burst Top 10) within 7 days. Three burst variants are compared:
      B0  v0.3 formula: excess = short - long * c_l / c_s
      B1  volume-normalised excess (engine default on this branch)
      B2  volume-normalised z = (short - expected) / sqrt(expected)
    B1 was adopted from the weekday-volume problem (S0), before S2 was run;
    B2 is reported as an alternative only.
S2b (exploratory, added AFTER the first S2 run showed the results below; not part of
    the pre-registered criterion):
      * success within 30 days instead of 7 (press releases follow the papers)
      * EurekAlert! with "Business Announcement" releases kept (NASA mission news
        such as "Curiosity ready to rove Mars" carries that type)

Differences from E11 (run_sprint3.py): rankings are checked once per day (at the
end of the day) instead of after every article, because EurekAlert! has ~100
releases per weekday. Event windows: 7 days before to 7 days after.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from collections import Counter, deque
from datetime import date as Date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trendpulse.cases import GENERAL_EVENTS, SCIENCE_EVENTS  # noqa: E402
from trendpulse import data as tp_data  # noqa: E402
from trendpulse.data import DATASETS, load_stream, quality_report  # noqa: E402
from trendpulse.decaying import DecayingWindow  # noqa: E402
from trendpulse.memory import deep_sizeof  # noqa: E402
from trendpulse.ranking import ABSORB_RATIO, absorb, burst_scores  # noqa: E402

OUT = ROOT / "experiments" / "results" / "science"
FIG = OUT / "figures"

K = 20
HALF_LIFE_DAYS = 7.0
THETA = 0.5
BURST_RATIO = 7.0
BURST_MIN = 3.0
BURST_K = 10
SUCCESS_DAYS, LATE_DAYS, BEFORE = 7, 30, 7
COMPARE_EVERY = 28          # days between exact-baseline comparisons (the exact Top K is O(#keys))
STABILITY_GAP = 28          # Top 20 overlap between day t and day t + 28
MEMORY_DATES = ["2005-06-01", "2010-06-01", "2015-06-01", "2020-06-01", "2024-06-01"]
WARM_FROM = {"eurekalert": "2002-01-01", "huffpost-science": "2012-06-01", "huffpost": "2012-06-01"}

C_LONG = 1.0 - 0.5 ** (1.0 / HALF_LIFE_DAYS)
C_SHORT = 1.0 - 0.5 ** (1.0 / (HALF_LIFE_DAYS / BURST_RATIO))


def ranked(window, k):
    return absorb(window.top_k(3 * k), k, ABSORB_RATIO)


def burst_z(short, long, min_short, k):
    """B2: volume-normalised Poisson-style z score."""
    factor = short.total() / long.total() if long.total() else long.c / short.c
    out = []
    for w, s in short.items():
        if s < min_short:
            continue
        e = max(long.score(w), 1.0) * factor
        if s <= e:
            continue
        out.append((w, (s - e) / math.sqrt(e)))
    out.sort(key=lambda x: (-x[1], x[0]))
    return out[:k]


def burst_lists(short, long):
    """{variant: [keyword, ...]} burst Top 10 after phrase absorption (engine rule)."""
    b0 = burst_scores(short, long, BURST_MIN, 3 * BURST_K, volume_norm=False)
    b1 = burst_scores(short, long, BURST_MIN, 3 * BURST_K, volume_norm=True)
    b2 = burst_z(short, long, BURST_MIN, 3 * BURST_K)
    return {
        "B0": [w for w, _ in absorb([(r["keyword"], r["excess"]) for r in b0], BURST_K, ABSORB_RATIO)],
        "B1": [w for w, _ in absorb([(r["keyword"], r["excess"]) for r in b1], BURST_K, ABSORB_RATIO)],
        "B2": [w for w, _ in absorb(b2, BURST_K, ABSORB_RATIO)],
    }


# ---------------------------------------------------------------------- S0 profile
def profile(name, arts):
    per_year = Counter(a.date[:4] for a in arts)
    days = Counter(a.date for a in arts)
    by_year_days: dict[str, list[int]] = {}
    for d, n in days.items():
        by_year_days.setdefault(d[:4], []).append(n)
    weekday = Counter(Date.fromisoformat(a.date).weekday() for a in arts)
    tot = sum(weekday.values())
    words = Counter()
    for a in arts:
        words.update(a.tokens)
    return {
        "dataset": name, "label": DATASETS[name].label, "articles": len(arts),
        "first_date": arts[0].date, "last_date": arts[-1].date,
        "per_year": dict(sorted(per_year.items())),
        "median_per_active_day": {y: statistics.median(v) for y, v in sorted(by_year_days.items())},
        "weekday_share": [round(weekday[i] / tot, 4) for i in range(7)],
        "top_words": words.most_common(40),
        "quality": quality_report(dataset=name),
    }


# ---------------------------------------------------------------------- S1 + S2 replay
def replay(name, arts, events, light=False):
    """light=True: case studies only (no exact baseline, no memory measurement)."""
    docs = [a.tokens + a.phrases for a in arts]
    day = [Date.fromisoformat(a.date).toordinal() for a in arts]
    long_w = DecayingWindow(C_LONG, THETA)
    short_w = DecayingWindow(C_SHORT, THETA)
    exact = DecayingWindow(C_LONG)
    warm = Date.fromisoformat(WARM_FROM[name]).toordinal()
    first_o, last_o = day[0], day[-1]
    ev = []
    for d, exprs, label, group in events:
        o = Date.fromisoformat(d).toordinal()
        if not first_o <= o <= last_o:
            continue
        ev.append({"date": d, "exprs": exprs, "label": label, "group": group, "o": o,
                   "top_day": None, "top_expr": None, "best_rank": None, "before": False,
                   "burst": {v: None for v in ("B0", "B1", "B2")}, "burst_expr": {},
                   "burst_before": {v: False for v in ("B0", "B1", "B2")},
                   "mentions_7d": 0, "mentions_30d": 0, "mentions_prev_7d": 0, "best_full_rank": None, "headlines": []})
    out_of_range = [{"date": d, "label": l} for d, _, l, _ in events
                    if not first_o <= Date.fromisoformat(d).toordinal() <= last_o]
    recent: Counter = Counter()          # keyword -> articles in the last 7 days
    recent_days: deque = deque()         # (ordinal, Counter) of those days
    compare, mem, thin, novel, stability_snaps = [], [], [], {"B0": [], "B1": [], "B2": []}, {}
    mem_todo = [Date.fromisoformat(x).toordinal() for x in MEMORY_DATES]
    t0 = time.perf_counter()
    prev_o = None
    n = len(arts)
    i = 0
    while i < n:
        o = day[i]
        today: Counter = Counter()
        j = i
        while j < n and day[j] == o:
            steps = 0 if prev_o is None or j > i else o - prev_o
            long_w.add(docs[j], steps)
            short_w.add(docs[j], steps)
            if not light:
                exact.add(docs[j], steps)
            today.update(docs[j])
            for e in ev:
                if not e["o"] - SUCCESS_DAYS <= o < e["o"] + LATE_DAYS:
                    continue
                if not any(x in docs[j] for x in e["exprs"]):
                    continue
                if o < e["o"]:
                    e["mentions_prev_7d"] += 1
                    continue
                e["mentions_30d"] += 1
                if o < e["o"] + SUCCESS_DAYS:
                    e["mentions_7d"] += 1
                if len(e["headlines"]) < 5:
                    e["headlines"].append({"date": arts[j].date, "headline": arts[j].headline})
            j += 1
        prev_o = o
        recent_days.append((o, today))
        recent.update(today)
        while recent_days and recent_days[0][0] <= o - 7:
            recent.subtract(recent_days.popleft()[1])
        i = j
        if o < warm:
            continue
        # ---- day end ----------------------------------------------------------------
        top = [w for w, _ in ranked(long_w, K)]
        active = [e for e in ev if e["o"] - BEFORE <= o <= e["o"] + LATE_DAYS]
        if active:
            bl = burst_lists(short_w, long_w)
            for e in active:
                hit = next((x for x in e["exprs"] if x in top), None)
                if o < e["o"]:
                    e["before"] |= hit is not None
                    for v, lst in bl.items():
                        e["burst_before"][v] |= any(x in lst for x in e["exprs"])
                    continue
                dd = o - e["o"]
                if hit:
                    r = top.index(hit) + 1
                    if dd <= SUCCESS_DAYS:
                        e["best_rank"] = r if e["best_rank"] is None else min(e["best_rank"], r)
                    if e["top_day"] is None:
                        e["top_day"], e["top_expr"] = dd, hit
                for v, lst in bl.items():
                    bh = next((x for x in e["exprs"] if x in lst), None)
                    if bh and e["burst"][v] is None:
                        e["burst"][v], e["burst_expr"][v] = dd, bh
                # rank among all kept keywords (no absorption), best expression, first 7 days
                for x in (e["exprs"] if dd <= SUCCESS_DAYS else ()):
                    s = long_w.score(x)
                    if s > 0:
                        fr = 1 + sum(1 for _, y in long_w.items() if y > s)
                        e["best_full_rank"] = fr if e["best_full_rank"] is None else min(e["best_full_rank"], fr)
        if o % 7 == 3:       # weekly (fixed weekday): thin evidence, burst novelty, stability
            counts = [recent[w] for w in top]
            thin.append((Date.fromordinal(o).year, sum(1 for c in counts if c <= 2) / max(1, len(counts)),
                         statistics.median(counts) if counts else 0))
            stability_snaps[o] = set(top)
            bl = burst_lists(short_w, long_w)
            for v in ("B0", "B1", "B2"):
                if bl[v]:
                    novel[v].append(sum(1 for w in bl[v] if w not in top) / len(bl[v]))
        if not light and (o - warm) % COMPARE_EVERY == 0:
            etop = [w for w, _ in ranked(exact, K)]
            compare.append({"date": Date.fromordinal(o).isoformat(), "pruned": len(long_w), "exact": len(exact),
                            "overlap": len(set(top) & set(etop)) / K, "same_order": top == etop})
        if not light and mem_todo and o >= mem_todo[0]:
            mem_todo.pop(0)
            mem.append({"date": Date.fromordinal(o).isoformat(),
                        "pruned_keys": len(long_w), "exact_keys": len(exact),
                        "pruned_bytes": deep_sizeof([long_w._vals, long_w._heap]),
                        "exact_bytes": deep_sizeof([exact._vals])})
    elapsed = time.perf_counter() - t0
    stab = [len(stability_snaps[o] & stability_snaps[o - STABILITY_GAP]) / K
            for o in stability_snaps if o - STABILITY_GAP in stability_snaps]
    stab_by_year: dict[int, list[float]] = {}
    for o in stability_snaps:
        if o - STABILITY_GAP in stability_snaps:
            stab_by_year.setdefault(Date.fromordinal(o).year, []).append(
                len(stability_snaps[o] & stability_snaps[o - STABILITY_GAP]) / K)
    thin_by_year: dict[int, list] = {}
    for y, t, m in thin:
        thin_by_year.setdefault(y, []).append((t, m))
    rows = []
    for e in ev:
        rows.append({
            "event": e["label"], "date": e["date"], "group": e["group"], "exprs": e["exprs"],
            "top_day": e["top_day"], "top_expr": e["top_expr"], "best_rank": e["best_rank"],
            "in_top_before": e["before"], "best_full_rank": e["best_full_rank"],
            "top_success": e["top_day"] is not None and e["top_day"] <= SUCCESS_DAYS,
            "burst_day": e["burst"], "burst_expr": e["burst_expr"], "in_burst_before": e["burst_before"],
            "burst_success": {v: d is not None and d <= SUCCESS_DAYS for v, d in e["burst"].items()},
            "top_success_30d": e["top_day"] is not None,
            "burst_success_30d": {v: d is not None for v, d in e["burst"].items()},
            "mentions_7d": e["mentions_7d"], "mentions_30d": e["mentions_30d"], "mentions_prev_7d": e["mentions_prev_7d"],
            "headlines": e["headlines"],
        })
    agree = [c["overlap"] for c in compare]
    return {
        "dataset": name, "seconds": round(elapsed, 1), "events": rows, "events_out_of_range": out_of_range,
        "compare": compare, "memory": mem,
        "overlap_mean": statistics.mean(agree) if agree else None,
        "overlap_min": min(agree) if agree else None,
        "same_order_pct": 100 * statistics.mean(c["same_order"] for c in compare) if compare else None,
        "reduction_pct_mean": 100 * statistics.mean(1 - c["pruned"] / c["exact"] for c in compare) if compare else None,
        "stability_28d_mean": statistics.mean(stab) if stab else None,
        "stability_28d_by_year": {y: round(statistics.mean(v), 3) for y, v in sorted(stab_by_year.items())},
        "thin_share_by_year": {y: round(statistics.mean(t for t, _ in v), 3) for y, v in sorted(thin_by_year.items())},
        "median_evidence_by_year": {y: statistics.mean(m for _, m in v) for y, v in sorted(thin_by_year.items())},
        "burst_novel_share": {v: (statistics.mean(x) if x else None) for v, x in novel.items()},
        "final_top20": [w for w, _ in ranked(long_w, K)],
    }


# ---------------------------------------------------------------------- reports
def pct(x, d=1):
    return "-" if x is None else f"{100 * x:.{d}f}%"


def score(rows, key=None, late=False):
    if key is None:
        return sum(r["top_success_30d" if late else "top_success"] for r in rows)
    return sum(r["burst_success_30d" if late else "burst_success"][key] for r in rows)


def summary_md(res) -> str:
    P, R = res["profile"], res["replay"]
    names = [n for n in ("eurekalert", "huffpost-science", "huffpost") if n in P]
    L = ["# science-scope 실험 결과 (S0~S2)\n",
         f"- 실행: {res['run_date']} · `python experiments/run_science.py` · 설정: 날짜 감쇠 반감기 {HALF_LIFE_DAYS:g}일, "
         f"θ={THETA}, K={K}, 두 단어 묶기, 급상승 반감기 비 {BURST_RATIO:g}, 최소 점수 {BURST_MIN:g}",
         "- 사례 판정은 하루가 끝날 때 한 번씩 확인한다(E11은 기사마다). 사건일 0~7일 안 진입 = 성공.\n",
         "## S0. 데이터 비교\n",
         "| | " + " | ".join(P[n]["label"] for n in names) + " |",
         "|---|" + "---|" * len(names),
         "| 기사 수 (정리 후) | " + " | ".join(f"{P[n]['articles']:,}" for n in names) + " |",
         "| 기간 | " + " | ".join(f"{P[n]['first_date']} ~ {P[n]['last_date']}" for n in names) + " |"]
    for y in ("2005", "2010", "2014", "2016", "2019", "2022", "2024"):
        L.append(f"| 하루 기사 수 중앙값 {y} | " + " | ".join(
            str(P[n]["median_per_active_day"].get(y, "-")) for n in names) + " |")
    L.append("| 요일별 비중 (월~일) | " + " | ".join(
        " / ".join(f"{100 * x:.0f}" for x in P[n]["weekday_share"]) for n in names) + " |")
    q = P["eurekalert"]["quality"] if "eurekalert" in P else None
    if q:
        L += ["", f"EurekAlert! 정리: 원본 {q['raw_rows']:,}건 → 연구 외 유형(연구비·수상·기업·도서·학회 안내) "
                  f"{q['dropped_non_research_type']:,}건, 2001년 이전 날짜 {q['dropped_before_2001']}건, 빈 제목 "
                  f"{q['dropped_empty_headline']}건, 같은 날 같은 제목(여러 기관 중복 게시) {q['dropped_cross_posted']:,}건 제거 → "
                  f"**{q['kept']:,}건**.", ""]
        L.append("EurekAlert! 제목 상위 키워드(과학 불용어 적용 후): " +
                 ", ".join(w for w, _ in P["eurekalert"]["top_words"][:25]) + "\n")
    L += ["## S1. 기본 파이프라인 (근사 vs 정확, 순위 성격)\n",
          "| | " + " | ".join(P[n]["label"] for n in names) + " |", "|---|" + "---|" * len(names),
          "| 저장 키워드 감소율 (평균) | " + " | ".join(pct(R[n]["reduction_pct_mean"] / 100) for n in names) + " |",
          "| Top 20 구성원 겹침 (평균 / 최저) | " + " | ".join(
              f"{pct(R[n]['overlap_mean'], 2)} / {pct(R[n]['overlap_min'], 0)}" for n in names) + " |",
          "| Top 20 순서 동일 | " + " | ".join(pct(R[n]["same_order_pct"] / 100) for n in names) + " |",
          "| 4주 뒤에도 Top 20에 남는 비율 | " + " | ".join(pct(R[n]["stability_28d_mean"]) for n in names) + " |",
          "| 근거 얇은(7일 2건 이하) Top 20 비율, 전체 평균 | " + " | ".join(
              pct(statistics.mean(R[n]["thin_share_by_year"].values())) if R[n]["thin_share_by_year"] else "-" for n in names) + " |",
          "| 급상승 Top 10 중 Top 20 밖 키워드 (B0 / B1 / B2) | " + " | ".join(
              " / ".join(pct(R[n]['burst_novel_share'][v], 0) for v in ("B0", "B1", "B2")) for n in names) + " |",
          ""]
    for n in names:
        if R[n]["memory"]:
            L.append(f"**{P[n]['label']} 집계 객체 크기** (근사 / 정확): " + " · ".join(
                f"{m['date'][:4]} {m['pruned_bytes'] / 1e6:.1f} / {m['exact_bytes'] / 1e6:.1f} MB "
                f"({m['pruned_keys']:,} / {m['exact_keys']:,}개)" for m in R[n]["memory"]))
    L += ["", "마지막 날 Top 20: "]
    for n in names:
        L.append(f"- {P[n]['label']} ({P[n]['last_date']}): " + ", ".join(R[n]["final_top20"]))
    L += ["", "## S2. 과학 사건 사례 평가 (사전 등록 31개)\n",
          "| 데이터 | 범위 안 사건 | Top 20 | 급상승 B0 (v0.3) | 급상승 B1 (기본) | 급상승 B2 (z) | 7일 동안 언급 0건 |",
          "|---|---|---|---|---|---|---|"]
    for n in ("eurekalert", "huffpost-science"):
        if n not in R:
            continue
        rows = R[n]["events"]
        m = len(rows)
        zero = sum(1 for r in rows if r["mentions_7d"] == 0)
        L.append(f"| {P[n]['label']} | {m} | {score(rows)}/{m} | {score(rows, 'B0')}/{m} | "
                 f"{score(rows, 'B1')}/{m} | {score(rows, 'B2')}/{m} | {zero} |")
    if "huffpost" in R:
        rows = R["huffpost"]["events"]
        L.append(f"| (참고) HuffPost 전체 · 일반 사건 26개 | {len(rows)} | {score(rows)}/{len(rows)} | "
                 f"{score(rows, 'B0')}/{len(rows)} | {score(rows, 'B1')}/{len(rows)} | {score(rows, 'B2')}/{len(rows)} | "
                 f"{sum(1 for r in rows if r['mentions_7d'] == 0)} |")
    L += ["", "### S2b. 탐색 분석 (첫 S2 결과를 본 뒤 추가 — 사전 등록 기준 아님)\n",
          "| 데이터 | 사건 | Top 20 7일 / 30일 | 급상승 B1 7일 / 30일 | 언급 0건 7일 / 30일 |", "|---|---|---|---|---|"]
    for n, lab in (("eurekalert", None), ("eurekalert+business", "EurekAlert! + Business Announcement"),
                   ("huffpost-science", None)):
        if n not in R:
            continue
        rows = R[n]["events"]
        m = len(rows)
        L.append(f"| {lab or P[n]['label']} | {m} | {score(rows)} / {score(rows, late=True)} | "
                 f"{score(rows, 'B1')} / {score(rows, 'B1', late=True)} | "
                 f"{sum(1 for r in rows if r['mentions_7d'] == 0)} / {sum(1 for r in rows if r['mentions_30d'] == 0)} |")
    oor = R.get("eurekalert", {}).get("events_out_of_range", [])
    if oor:
        L.append("\n데이터 범위 밖이라 제외: " + ", ".join(f"{e['label']}({e['date']})" for e in oor))
    L.append("\n사건별 상세: `casestudies.md`.")
    return "\n".join(L) + "\n"


def casestudies_md(res) -> str:
    L = ["# 과학 사건 사례 (S2)\n",
         "열: 일 = 사건일 기준 처음 진입한 날(0~7), `전` = 사건 전 7일 안에 이미 들어 있었음, "
         "최고 = 7일 안 최고 Top 20 순위, 전체 순위 = 흡수 전 전체 키워드 중 최고 순위, 언급 = 사건일부터 7일 동안 "
         "표현이 들어간 기사 수(30일 / 그 이전 7일). 진입 일수가 7보다 크면 S2b(30일) 기준에서만 성공.\n"]
    for n in ("eurekalert", "huffpost-science"):
        R = res["replay"].get(n)
        if not R:
            continue
        L += [f"## {DATASETS[n].label}\n",
              "| 사건 | 날짜 | 표현 | Top 20 | 최고 | 전체 순위 | B0 | B1 | B2 | 언급 |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for r in R["events"]:
            def cell(d, before):
                return ("전" if before else "") + ("-" if d is None else f"{d}일")
            L.append(f"| {r['event']} | {r['date']} | {', '.join(r['exprs'])} | "
                     f"{cell(r['top_day'], r['in_top_before'])} {r['top_expr'] or ''} | {r['best_rank'] or '-'} | "
                     f"{r['best_full_rank'] or '-'} | "
                     + " | ".join(cell(r['burst_day'][v], r['in_burst_before'][v]) for v in ("B0", "B1", "B2"))
                     + f" | {r['mentions_7d']} ({r['mentions_30d']} / {r['mentions_prev_7d']}) |")
        L.append("")
        L.append("근거 기사 예 (사건일부터 30일, 최대 3건):\n")
        for r in R["events"]:
            if r["headlines"]:
                L.append(f"- **{r['event']}**: " + " / ".join(f"{h['date']} {h['headline']}" for h in r["headlines"][:3]))
        L.append("")
    return "\n".join(L) + "\n"


def figures(res):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    FIG.mkdir(parents=True, exist_ok=True)
    P = res["profile"]
    fig, ax = plt.subplots(figsize=(8, 3.6))
    for n, col in (("eurekalert", "#5b4fd6"), ("huffpost", "#9aa0a6"), ("huffpost-science", "#e8710a")):
        if n in P:
            ys = sorted(P[n]["median_per_active_day"])
            ax.plot([int(y) for y in ys], [P[n]["median_per_active_day"][y] for y in ys], marker="o", ms=3,
                    color=col, label=P[n]["label"])
    ax.set_yscale("log")
    ax.set_ylabel("하루 기사 수 중앙값 (로그)")
    ax.legend(frameon=False, fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(FIG / "s0_density.png", dpi=150)
    plt.close(fig)

    R = res["replay"]
    names = [n for n in ("huffpost-science", "eurekalert") if n in R]
    labels = ["Top 20", "B0 v0.3", "B1 기본", "B2 z"]
    fig, ax = plt.subplots(figsize=(7, 3.4))
    w = 0.38
    for k, (n, col) in enumerate(zip(names, ("#e8710a", "#5b4fd6"))):
        rows = R[n]["events"]
        vals = [score(rows) / len(rows)] + [score(rows, v) / len(rows) for v in ("B0", "B1", "B2")]
        xs = [x + (k - 0.5) * w for x in range(4)]
        ax.bar(xs, vals, w, color=col, label=f"{DATASETS[n].label} ({len(rows)}개)")
        for x, v in zip(xs, vals):
            ax.text(x, v + 0.01, f"{100 * v:.0f}%", ha="center", fontsize=7)
    ax.set_xticks(range(4), labels)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("7일 안 진입한 사건 비율")
    ax.legend(frameon=False, fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(FIG / "s2_case_success.png", dpi=150)
    plt.close(fig)


def _font():
    try:
        import matplotlib
        from matplotlib import font_manager
        for name in ("Malgun Gothic", "AppleGothic", "NanumGothic", "Noto Sans CJK KR"):
            if any(f.name == name for f in font_manager.fontManager.ttflist):
                matplotlib.rcParams["font.family"] = name
                matplotlib.rcParams["axes.unicode_minus"] = False
                return
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--figures-only", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    _font()
    if args.figures_only:
        res = json.loads((OUT / "results.json").read_text(encoding="utf-8"))
    else:
        res = {"run_date": Date.today().isoformat(), "profile": {}, "replay": {}}
        for name, events in (("eurekalert", SCIENCE_EVENTS), ("huffpost-science", SCIENCE_EVENTS),
                             ("huffpost", GENERAL_EVENTS)):
            arts = load_stream(dataset=name)
            print(f"[{name}] {len(arts):,} articles", flush=True)
            res["profile"][name] = profile(name, arts)
            res["replay"][name] = replay(name, arts, events)
            r = res["replay"][name]
            print(f"  {r['seconds']}s  overlap {r['overlap_mean']}  stability {r['stability_28d_mean']}  "
                  f"top {score(r['events'])}/{len(r['events'])}  B0 {score(r['events'], 'B0')}  "
                  f"B1 {score(r['events'], 'B1')}  B2 {score(r['events'], 'B2')}", flush=True)
        info = DATASETS["eurekalert"]
        wide = tp_data.EUREKALERT_TYPES | {"Business Announcement"}
        arts, rep = tp_data._build_eurekalert(info.raw_path, info, types=wide)
        print(f"[eurekalert+business] {len(arts):,} articles", flush=True)
        r = res["replay"]["eurekalert+business"] = replay("eurekalert", arts, SCIENCE_EVENTS, light=True)
        r["quality"] = rep
        print(f"  {r['seconds']}s  top {score(r['events'])}/{len(r['events'])}  B1 {score(r['events'], 'B1')}", flush=True)
        (OUT / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "summary.md").write_text(summary_md(res), encoding="utf-8")
    (OUT / "casestudies.md").write_text(casestudies_md(res), encoding="utf-8")
    try:
        figures(res)
    except ModuleNotFoundError as exc:      # matplotlib missing: text results are still written
        print(f"figures skipped ({exc}); pip install -r requirements.txt, then --figures-only")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
