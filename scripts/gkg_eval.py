"""Step 12: evaluate the live run (rules v1.3, unchanged) and make the human judgment tables.

Inputs (read only): data/gdelt_live/state/{en,ko}.pkl (live engine states), the en / ko slim files,
the ground-truth result (experiments/results/gkg/live/ground_truth_<backfill start>_<today>.json),
experiments/results/gkg/live/live_update_*.json and data/gdelt_live/logs/live_update_*.log.

  L2  every en new-issue event whose surge_time is on or after the evaluation start (rules eval_range:
      backfill start + 7 days = 2026-11-07): 4 classes, delay median, disaster vs other,
      name_unmatched; open 7-day windows counted as "진행 중" and left out of the ratios
      (trendpulse/gkg_eval.py). Post hoc (rules/live_rules_posthoc_v1.yaml): the same table for
      major events, N = 20, 50, 100 distinct overseas outlets.
  L4  ground-truth pairing (gkg_truth.match_ground_truth) of the kept ground-truth events.
  L7  live_update reports since the backfill started and the run_live_update.bat logs.
  judge/L1.csv  50 random matched en<->ko key pairs (seed rules seeds.L1_sampling)
  judge/L3.csv  30 random closed none_within_7d events + 20 of the major (N = screen default) ones
                (seed rules seeds.L3_sampling), with the Korean search term (Wikidata, cached in
                data/gdelt_live/recheck) and a Naver news search link; judgment columns left empty.

  python scripts/gkg_eval.py
Writes experiments/results/gkg/live/eval_<today>.json and eval_<today>.md, and judge/L1.csv, judge/L3.csv.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
from trendpulse import gkg_cards, gkg_eval as E, gkg_truth  # noqa: E402
from trendpulse.gkg_gap import CLASSES  # noqa: E402
from trendpulse.gkg_live import load_state  # noqa: E402
from trendpulse.gkg_recheck import KoreanTerms, _Http, english_name, http_get  # noqa: E402

RULES = os.path.join("rules", "live_rules_v1.yaml")
POSTHOC = os.path.join("rules", "live_rules_posthoc_v1.yaml")
L1_COLUMNS = ["en_key", "ko_key", "방식", "en_제목1", "en_제목2", "ko_제목1", "ko_제목2", "판정(같음/다름)", "메모"]
L3_COLUMNS = ["구분", "사건_id", "키", "한국어_검색어", "surge_날짜(KST)", "네이버_뉴스_검색", "판정(보도 있음/없음)", "메모"]


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def seed_of(name: str) -> int:
    with open(RULES, encoding="utf-8") as f:
        m = re.search(rf"^\s*{name}:\s*(\d+)", f.read(), re.M)
    if not m:
        raise ValueError(f"seed {name} not in {RULES}")
    return int(m.group(1))


def iso(t):
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def pct(x):
    return "–" if x is None else f"{100 * x:.1f}%"


def num(x, d=1):
    return "–" if x is None else f"{x:.{d}f}"


def md_l2(title: str, rep: dict) -> list[str]:
    out = [f"#### {title}", "",
           "| 구분 | 사건 | 창 닫힘 | 진행 중 | 한국 먼저 | 6시간 안 | 6시간~7일 | 7일 안에 없음 | 지연 중앙값(h) | name_unmatched |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, lab in (("all", "전체"), ("disaster", "재난"), ("other", "기타")):
        t = rep[name]
        cells = [f"{t['counts'][c]} ({pct(t['ratios'][c])})" for c in CLASSES]
        out.append(f"| {lab} | {t['events']} | {t['closed']} | {t['in_progress']} | " + " | ".join(cells)
                   + f" | {num(t['delay_median_hours'])} (n={t['covered']}) | {t['name_unmatched']} |")
    out.append("")
    return out


def head_status(url: str) -> int:
    """HTTP status of a HEAD request (redirects followed)."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "TrendPulse-course-project/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, TimeoutError):
        return -1


def main() -> int:
    today = datetime.now(timezone.utc).date()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", default=os.path.join("data", "gdelt_live"))
    ap.add_argument("--results", default=os.path.join("experiments", "results", "gkg", "live"))
    ap.add_argument("--backfill", default=None, help="backfill_<date>.json (default: newest)")
    ap.add_argument("--truth", default=None, help="ground truth result (default: from the backfill start to today)")
    ap.add_argument("--no-terms", action="store_true", help="L3 without Wikidata (English names as terms)")
    args = ap.parse_args()
    os.chdir(REPO)
    t0 = time.time()

    bf_path = args.backfill or sorted(glob.glob(os.path.join(args.results, "backfill_*.json")))[-1]
    with open(bf_path, encoding="utf-8") as f:
        bf = json.load(f)
    start = date.fromisoformat(bf["rules"]["backfill_start_utc"])
    eval_start = date.fromisoformat(bf["rules"]["eval_start_utc"])
    es = datetime(eval_start.year, eval_start.month, eval_start.day, tzinfo=timezone.utc).timestamp()
    truth_path = args.truth or os.path.join(args.results, f"ground_truth_{start}_{today}.json")
    posthoc = E.load_posthoc(POSTHOC)

    print("[load] engine states")
    states = {s: os.path.join(args.live, "state", f"{s}.pkl") for s in ("en", "ko")}
    hashes = {f"state/{s}.pkl": sha256(p) for s, p in states.items()}
    (en, _, en_meta), (ko, _, ko_meta) = load_state(states["en"]), load_state(states["ko"])
    en_end = E.parse_stamp(en_meta["last_slot"]) + 900
    ko_end = E.parse_stamp(ko_meta["last_slot"]) + 900
    events = [ev for ev in en.new_events if ev.get("kind") == "first" and ev["t"] >= es]
    print(f"[events] {len(events)} first entries since {eval_start}; building events (slim index) ...")
    prep = gkg_cards.prepare_events(en, ko, args.live, events, en_end)
    rows = prep["rows"]
    for r in rows:
        r["window_closed"] = E.window_closed(r, ko_end)
    print(f"[events] {len(rows)} events, {time.time() - t0:.0f} s")

    l2 = E.l2_report(rows, ko_end)
    l2m = E.l2_major(rows, ko_end, posthoc["thresholds"])

    with open(truth_path, encoding="utf-8") as f:
        truth = json.load(f)
    pairs = gkg_truth.match_ground_truth(truth["events"], rows, prep["event_arts"], prep["truth_rules"])
    for gt, p in zip(truth["events"], pairs):       # diagnostic only: why an unpaired truth event failed
        checks = [gkg_truth.check_pair(gt, r, prep["event_arts"][r["event_id"]], prep["truth_rules"]) for r in rows]
        in_time = [c for c in checks if c["time_ok"]]
        p["diag"] = {"events_in_time_window": len(in_time),
                     "best_location_share": max((c["location_share"] for c in in_time), default=None),
                     "in_time_and_disaster": sum(1 for c in in_time if c["disaster_ok"]),
                     "in_time_and_location": sum(1 for c in in_time if c["location_ok"])}
    l4 = {"summary": E.l4_summary(pairs, en_end), "pairs": pairs, "excluded": truth.get("excluded"),
          "truth_file": truth_path.replace(os.sep, "/")}

    bf_t = E.parse_iso(bf["run_at_utc"])
    reports = []
    for p in sorted(glob.glob(os.path.join(args.results, "live_update_*.json"))):
        with open(p, encoding="utf-8") as f:
            r = json.load(f)
        if E.parse_iso(r["run_at_utc"]) >= bf_t:
            reports.append(r)
    bat = []
    for p in sorted(glob.glob(os.path.join(args.live, "logs", "live_update_*.log"))):
        with open(p, encoding="utf-8", errors="replace") as f:
            bat += E.parse_bat_log(f.read())
    l7 = E.l7_summary(reports, bat)
    days = [str(start + timedelta(days=i)) for i in range((today - start).days + 1)]
    l7["missing_recheck"] = {"checked_at_utc": iso(time.time()),
                             "note": "slots marked .missing (HTTP 404 when downloaded) asked again; a .missing mark is final, "
                                     "so a slot that is there now was never fed",
                             **{s: E.recheck_missing(os.path.join(args.live, s, "slim"), suffix, days, head_status)
                                for s, suffix in (("en", ".gkg.csv.zip"), ("ko", ".translation.gkg.csv.zip"))}}
    l7["backfill"] = {"file": bf_path.replace(os.sep, "/"), "seconds_total": bf.get("seconds_total"),
                      "totals": bf.get("totals"), "catch_up_runs": len(bf["phases"]["engine"]["runs"])}

    # judgment tables
    os.makedirs(os.path.join(args.results, "judge"), exist_ok=True)
    s1, s3 = seed_of("L1_sampling"), seed_of("L3_sampling")
    l1 = E.l1_rows(prep["matches"], prep["surge"], prep["en_idx"], prep["ko_idx"], s1, 50)
    E.write_csv(os.path.join(args.results, "judge", "L1.csv"), l1, L1_COLUMNS)
    sample = E.l3_sample(rows, ko_end, posthoc["default"], s3)
    terms = {}
    kt = None if args.no_terms else KoreanTerms(os.path.join(args.live, "recheck", "wikidata_ko_terms.json"),
                                                _Http(http_get, time.sleep, 1.0))
    for r, _ in sample:
        k = r["keys"][0]
        terms[k] = kt.term(english_name(k)) if kt else {"term": english_name(k), "source": "english_name"}
    l3 = E.l3_rows(sample, terms)
    E.write_csv(os.path.join(args.results, "judge", "L3.csv"), l3, L3_COLUMNS)
    judge = {"L1": {"file": "judge/L1.csv", "rows": len(l1), "population": sum(1 for m in prep["matches"].values()),
                    "seed": s1, "methods": E._count(r["방식"] for r in l1)},
             "L3": {"file": "judge/L3.csv", "rows": len(l3), "seed": s3, "major_N": posthoc["default"],
                    "labels": E._count(r["구분"] for r in l3),
                    "population_all": sum(1 for r in rows if r["class"] == "none_within_7d" and r["window_closed"]),
                    "population_major": sum(1 for r in rows if r["class"] == "none_within_7d" and r["window_closed"]
                                            and E.is_major(r, posthoc["default"])),
                    "term_sources": E._count(t.get("source") for t in terms.values()),
                    "naver_period": "KST dates surge - 1 day .. surge + 7 days, query in double quotes"}}

    out = {
        "command": " ".join([os.path.basename(sys.executable)] + sys.argv), "run_at_utc": iso(time.time()),
        "rules": {"file": RULES, "sha256": sha256(RULES), "version": "1.3",
                  "posthoc_file": POSTHOC, "posthoc_sha256": sha256(POSTHOC), "posthoc": posthoc},
        "range": {"backfill_start_utc": str(start), "eval_start_utc": str(eval_start), "eval_end_utc": str(today),
                  "en_data_end_utc": iso(en_end), "ko_data_end_utc": iso(ko_end),
                  "window_closed_rule": "surge_time + 7d <= ko data end"},
        "inputs": {**hashes, "ground_truth": {"file": truth_path.replace(os.sep, "/"), "sha256": sha256(truth_path)},
                   "backfill": {"file": bf_path.replace(os.sep, "/"), "sha256": sha256(bf_path)},
                   "live_update_reports": len(reports)},
        "seeds": {"L1_sampling": s1, "L3_sampling": s3},
        "L2": {"primary": l2, "major_post_hoc": l2m},
        "L4": l4, "L7": l7, "judge": judge,
        "events": [{k: r.get(k) for k in ("event_id", "keys", "surge_time_utc", "class", "gap_hours", "ko_keys",
                                           "outlets", "articles", "disaster", "disaster_share", "window_closed",
                                           "first_covered_utc", "baseline_b", "threshold", "bin_counts")} for r in rows],
        "seconds": round(time.time() - t0, 1),
    }
    base = os.path.join(args.results, f"eval_{today}")
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    with open(base + ".md", "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(markdown(out)) + "\n")
    print(f"saved {base}.json, {base}.md, judge/L1.csv ({len(l1)}), judge/L3.csv ({len(l3)}) in {out['seconds']} s")
    return 0


def markdown(o: dict) -> list[str]:
    rg, l2, l4, l7 = o["range"], o["L2"], o["L4"], o["L7"]
    L = [f"# Live 평가 {rg['eval_end_utc']} (규칙 v1.3)", "",
         f"- 명령: `{o['command']}` · 실행 {o['run_at_utc']} · {o['seconds']} s",
         f"- 평가 범위: surge {rg['eval_start_utc']} 이후 ~ 데이터 끝 (en {rg['en_data_end_utc']}, ko {rg['ko_data_end_utc']})",
         f"- 백필 시작 {rg['backfill_start_utc']} · 7일 창 닫힘 = surge + 7일 <= ko 데이터 끝",
         f"- 입력 해시: en.pkl `{o['inputs']['state/en.pkl'][:16]}…`, ko.pkl `{o['inputs']['state/ko.pkl'][:16]}…`, "
         f"정답 `{o['inputs']['ground_truth']['sha256'][:16]}…`, 규칙 `{o['rules']['sha256'][:16]}…`, "
         f"사후 규칙 `{o['rules']['posthoc_sha256'][:16]}…`", "",
         "## L2 한국 보도 격차 (주 결과, 사전 등록)", "",
         "비율은 7일 창이 닫힌 사건만으로 계산. 진행 중 사건은 따로 셈. 지연 = 첫 한국 보도(덮인 날) − surge (음수 = 한국 먼저).", ""]
    L += md_l2("전체 사건", l2["primary"])
    t = l2["primary"]["all"]
    L += [f"진행 중 {t['in_progress']}건의 잠정 분류: " + ", ".join(f"{E.CLASS_KO[c]} {t['in_progress_counts'][c]}" for c in CLASSES)
          + f" (name_unmatched {t['in_progress_name_unmatched']})", "",
          "## L2 주요 사건만 (사후 분석, 보조 결과)", "",
          "rules/live_rules_posthoc_v1.yaml: 사건 기사(surge~+24h)의 서로 다른 해외 매체 수 >= N. 첫 카드를 본 뒤 정한 기준이다.", ""]
    for n, rep in l2["major_post_hoc"].items():
        L += md_l2(f"[사후 분석] 해외 매체 {n}곳 이상", rep)
    s = l4["summary"]
    L += ["## L4 정답 사건 짝짓기", "",
          f"표본 {s['n_truth']}건 (USGS M6+ · GDACS orange/red, 제외 {len(l4['excluded'] or [])}건). "
          f"포착 {s['captured']}/{s['n_truth']} · 포착 지연 중앙값 {num(s['detection_delay_median_hours'])} h · "
          f"한국 보도 {s['korean_covered']}건, 지연 중앙값 {num(s['korean_delay_median_hours'])} h. "
          f"데이터 끝 48시간 안에 일어난 정답 {s.get('truth_within_48h_of_data_end', 0)}건은 아직 포착될 수 있음.", "",
          "| 정답 | 종류 | 발생 (UTC) | 포착 | 사건 | 키 | 포착 지연(h) | 한국 보도 지연(h) | 한국 분류 | 0~48h 사건 수 | 그중 재난 | 최대 위치 비율 |",
          "|---|---|---|---|---|---|---:|---:|---|---:|---:|---:|"]
    for p in l4["pairs"]:
        dg = p.get("diag", {})
        L.append(f"| {p['truth_id']} | {p['type']} | {p['occurred_utc']} | {'예' if p['event_id'] else '아니오'} | "
                 f"{p['event_id'] or ''} | {', '.join(p['keys'][:3])} | {num(p['detection_delay_hours'])} | "
                 f"{num(p['korean_delay_hours'])} | {E.CLASS_KO.get(p['korean_class'], '') if p['event_id'] else ''} | "
                 f"{dg.get('events_in_time_window', '')} | {dg.get('in_time_and_disaster', '')} | {num(dg.get('best_location_share'), 2)} |")
    L += ["", "진단 열(규칙 밖, 참고용): 발생 후 0~48시간에 surge가 있는 신규 이슈 사건 수, 그중 재난 테마 30% 이상인 수, "
          "그 사건들의 '진앙 R km 안 장소를 언급한 기사 비율' 최댓값 (기준 0.30)."]
    L += ["", "## L7 운영", "",
          f"live_update 실행 {l7['runs']}회 (백필 따라잡기 {l7['backfill_runs']}, 일반 {l7['regular_runs']}) · "
          f"따라잡기 성공(마지막 backlog 0): {'예' if l7['catch_up_ok'] else '아니오'} · "
          f"bat 실행 {l7['bat_runs']['runs']}회, 종료 코드 {l7['bat_runs']['exit_counts']}, 잠금 충돌 {l7['bat_runs']['lock_busy']}", "",
          "| 스트림 | 게시→갱신 지연 중앙값/최대 (분, 일반 실행) | 빠진 파일(404) | 멈춘 실행 | 마지막 슬롯 | 상태 파일 |",
          "|---|---|---:|---:|---|---:|"]
    for st in ("en", "ko"):
        x = l7[st]
        L.append(f"| {st} | {num(x['delay_minutes_median'])} / {num(x['delay_minutes_max'])} (n={x['delay_n']}) | "
                 f"{x['missing_404_total']} | {x['stopped_runs']} | {x['last_slot']} | "
                 f"{(x['state_bytes_last'] or 0) / 1e6:.1f} MB |")
    L += ["", f"일반 실행 시간 중앙값 {num(l7['regular_seconds_median'])} s, 최대 {num(l7['regular_seconds_max'])} s. "
          "게시 시각은 기록되지 않아 슬롯 시각(GDELT 파일 이름)을 게시 시각으로 썼다 (실제 게시는 그보다 늦을 수 있음).", "",
          f"백필: {l7['backfill']['seconds_total']} s, 따라잡기 {l7['backfill']['catch_up_runs']}회.", "",
          "빠진 슬롯 재확인 ({}): ".format(l7["missing_recheck"]["checked_at_utc"])
          + "; ".join(f"{st} {l7['missing_recheck'][st]['checked']}개 중 지금 서버에 있음 {len(l7['missing_recheck'][st]['now_available'])}"
                      f" {l7['missing_recheck'][st]['now_available']}, 여전히 404 {len(l7['missing_recheck'][st]['still_404'])}"
                      for st in ("en", "ko"))
          + ". `.missing` 표시는 다시 받지 않으므로, 늦게 올라온 슬롯은 엔진에 들어가지 않았다.", "",
          "## 사람 판정 표", "",
          f"- judge/L1.csv: 맞춘 키 쌍 {o['judge']['L1']['population']}개 중 {o['judge']['L1']['rows']}개 (시드 {o['judge']['L1']['seed']}), 방식 {o['judge']['L1']['methods']}",
          f"- judge/L3.csv: 창 닫힌 none_within_7d {o['judge']['L3']['population_all']}건 중 30 + 주요(N={o['judge']['L3']['major_N']}) "
          f"{o['judge']['L3']['population_major']}건 중 20 (시드 {o['judge']['L3']['seed']}), 행 {o['judge']['L3']['rows']} {o['judge']['L3']['labels']}, "
          f"검색어 출처 {o['judge']['L3']['term_sources']}", "- 판정 열은 비어 있음."]
    return L


if __name__ == "__main__":
    sys.exit(main())
