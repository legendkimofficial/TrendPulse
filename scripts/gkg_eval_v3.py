"""Post-hoc v3 scoring on the human-only sample L3h (rules/live_rules_posthoc_v3.yaml), in two stages so
that the search results are saved BEFORE the human judgments are read (rule v3 "order").

  python scripts/gkg_eval_v3.py search     # 1) LLM Korean terms (prompt terms-2) + Google News Korea search
  python scripts/gkg_eval_v3.py score      # 2) read judge/L3h_final.csv, score v1 / v2 / v3 once
  python scripts/gkg_eval_v3.py rescore    # reproduce: committed files only, no network, no LLM key

search: the 30 events of judge/L3h_sample.json (keys, surge times, labels; no judgments). Representative
  titles as in rule v3 (event.articles of rules v1.2, 24 h, first 5 distinct titles); the recomputed surge
  time must equal the frozen one. Terms from a fresh cache (data/gdelt_live/llm_eval_v3/), so every term is
  made by the current prompt. Google News: gkg_recheck.recheck_terms (unquoted, window surge - 24 h ..
  surge + 7 d, union of items). Saved to v3_L3h_search_<UTC date>.json; running it again keeps the events
  that worked and retries only failed LLM calls / searches (no parameter changes).
score: refuses if an eval_v3_*.json already exists (scored once). v1 = class in eval_2026-11-30.json,
  v2 = class in eval_v2_2026-11-30.json (both frozen, matched by event id, keys and surge time), v3 = the
  saved search. Human 애매 rows are excluded. Writes eval_v3_<UTC date>.json / .md and judge/L3h_scored.csv.
rescore: writes nothing. Checks that the terms in the saved search file are the entries of the committed
  LLM cache copy (llm_cache/l3h_v3/llm_terms.json, = data/gdelt_live/llm_eval_v3/llm_terms.json), recomputes
  every v3 verdict from the saved terms + saved Google News counts, scores v1 / v2 / v3 again exactly as
  ``score`` does and compares the result with the committed eval_v3_*.json. Exit 0 if everything matches.
"""
from __future__ import annotations

import csv
import glob
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
from trendpulse import gkg_eval as E, gkg_v3 as V3  # noqa: E402

LIVE = os.path.join("data", "gdelt_live")
RES = os.path.join("experiments", "results", "gkg", "live")
JUDGE = os.path.join(RES, "judge")
SAMPLE = os.path.join(JUDGE, "L3h_sample.json")
L3H_FINAL = os.path.join(JUDGE, "L3h_final.csv")
EVAL_V1 = os.path.join(RES, "eval_2026-11-30.json")
EVAL_V2 = os.path.join(RES, "eval_v2_2026-11-30.json")
RULES_V3 = os.path.join("rules", "live_rules_posthoc_v3.yaml")
LLM_CACHE = os.path.join(LIVE, "llm_eval_v3")
LLM_CACHE_COPY = os.path.join(RES, "llm_cache", "l3h_v3", "llm_terms.json")     # committed copy of LLM_CACHE terms
MIN_ARTICLES = 1
DEV_EXAMPLES = ["E0092", "E0030", "E0069", "E0075", "E0120"]       # llm_check_events_20261201T075036Z.json
PROMPT_NOTE = (
    "규칙 v3(커밋 abd3ca0)는 프롬프트 버전 terms-1을 적었으나, 이 채점은 terms-2(커밋 35ca714)로 검색어를 새로 만들었다. "
    "terms-2는 scripts/llm_check.py --events 5 의 개발 예시 5건(창이 닫힌 사건 중 해외 매체 수 상위 5건: "
    + ", ".join(DEV_EXAMPLES) + ")의 terms-1 검색어를 보고 고쳤다(사건 중심 한국어, 영어 금지, 알파벳 들어간 검색어 버림). "
    "L3h 사람 판정은 보지 않았다. 다만 개발 예시 중 E0069, E0120 두 건은 L3h 표본에도 들어 있어, 그 두 사건의 "
    "검색어(정답 아님)는 프롬프트 수정 때 보았다.")

SEARCH_NOTE = (
    "검색 단계는 2회 실행했다. 1회차(2026-12-01)에 E0069의 Google 뉴스 요청이 HTTP 429로 실패해, 규칙 v3(실패한 검색은 "
    "다음 실행에서 다시 시도)대로 2회차에 그 1건만 다시 검색했다(검색어는 1회차 캐시 그대로). 나머지 29건은 1회차 결과다.")
LATIN_NOTE = (
    "llm_failed 4건(E0051, E0114, E0156, E0178)은 모델이 BBC·BAFTA·GTA·FBI 같은 영문 약어를 모든 검색어에 넣어, "
    "terms-2의 '알파벳이 들어간 검색어는 버린다' 규칙으로 검색어가 하나도 남지 않은 경우다. 한국 언론도 이 약어를 그대로 쓰므로 "
    "이 규칙이 v3 재현율을 낮췄을 수 있다. 규칙대로 '보도 없음'으로 채점했고 다시 돌리지 않았다.")


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iso(t):
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rel(p: str) -> str:
    return p.replace(os.sep, "/")


def search_path() -> str:
    found = sorted(glob.glob(os.path.join(RES, "v3_L3h_search_*.json")))
    return found[-1] if found else os.path.join(RES, f"v3_L3h_search_{datetime.now(timezone.utc).date()}.json")


def trim_search(r: dict) -> dict:
    keep = {k: r.get(k) for k in ("status", "error", "query_url", "feed_items", "feed_capped", "count", "count_label",
                                  "window", "checked_at")}
    keep["per_term"] = r.get("per_term")
    keep["articles"] = [{"title": a["title"], "link": a["link"], "source": a["source"], "pub_utc": iso(a["pub_ts"])}
                        for a in r.get("articles") or []]
    return keep


# ---------------------------------------------------------------------------- stage 1
def stage_search() -> int:
    from trendpulse import gkg_gap, gkg_truth
    from trendpulse.gkg_l3h import parse_utc
    from trendpulse.gkg_live import load_state
    from trendpulse.gkg_llm import TERMS_VERSION, CardLlm, SolarClient, llm_config, representative_articles
    from trendpulse.gkg_recheck import _Http, http_get, recheck_terms
    t0 = time.time()
    cfg = llm_config()
    if cfg is None:
        raise SystemExit("no LLM configured (LLM_* / UPSTAGE_* environment variables)")
    with open(SAMPLE, encoding="utf-8") as f:
        sample = json.load(f)
    path = search_path()
    prev = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            prev = {e["event_id"]: e for e in json.load(f)["events"]}
    state = os.path.join(LIVE, "state", "en.pkl")
    print("[load] en state")
    en, _, _ = load_state(state)
    surge = gkg_gap.surge_times(en.new_events)
    evs = sample["events"]
    keys = sorted({k for e in evs for k in e["keys"]})
    ts = [parse_utc(e["surge_time_utc"]) for e in evs]
    day = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")  # noqa: E731
    idx = gkg_truth.index_slim_articles(os.path.join(LIVE, "en"), day(min(ts)), day(max(ts) + 86400), keys)
    llm = CardLlm(LLM_CACHE, SolarClient(cfg, os.path.join(LLM_CACHE, "llm_log.jsonl"), "korean_terms",
                                         budget_seconds=1800, max_calls=200), None)
    http = _Http(http_get, time.sleep, 1.0)
    rows, bad = [], []
    for e in evs:
        st = min(surge[k] for k in e["keys"])
        if iso(st) != e["surge_time_utc"]:
            bad.append(e["event_id"])
            continue
        p = prev.get(e["event_id"])
        if p and p["terms"].get("status") in ("ok", "invalid") and (p["terms"]["status"] == "invalid"
                                                                    or (p["search"] or {}).get("status") == "ok"):
            rows.append(p)
            print(f"{e['event_id']} kept from {os.path.basename(path)}")
            continue
        src = representative_articles(gkg_gap.event_articles(e["keys"], surge, idx, 24))
        tr = llm.korean_terms(e["keys"], st, src)
        sr = recheck_terms(tr["terms"], st, http, time.time()) if tr.get("status") == "ok" else None
        verdict, note = V3.verdict_v3(tr, sr, MIN_ARTICLES)
        rows.append({"event_id": e["event_id"], "label": e["label"], "keys": e["keys"], "surge_time_utc": e["surge_time_utc"],
                     "outlets": e["outlets"], "titles": [s["title"] for s in src],
                     "terms": {k: tr.get(k) for k in ("status", "terms", "model", "created_utc", "error", "raw", "cached")
                               if tr.get(k) is not None},
                     "search": trim_search(sr) if sr else None, "v3_verdict": verdict, "v3_note": note})
        print(f"{e['event_id']} {e['label']:<9} {tr.get('terms') or tr.get('status')} -> "
              f"{(sr or {}).get('status')} {(sr or {}).get('count')} => {verdict} ({note})")
    if bad:
        raise SystemExit(f"surge times differ from {SAMPLE}: {bad}")
    rows.sort(key=lambda r: r["event_id"])
    out = {"post_hoc": True, "stage": "search (no human judgment read)",
           "command": " ".join([os.path.basename(sys.executable)] + sys.argv), "run_at_utc": iso(time.time()),
           "llm": {"provider": cfg.get("name"), "base_url": cfg["base"], "model": cfg["model"], "prompt_version": TERMS_VERSION,
                   "cache": rel(LLM_CACHE), "stats": llm.stats["terms"], "calls_this_run": llm.terms_client.calls},
           "prompt_note": PROMPT_NOTE, "min_articles": MIN_ARTICLES, "google_news_calls_this_run": http.calls,
           "inputs": {"sample": {"file": rel(SAMPLE), "sha256": sha256(SAMPLE)},
                      "rules_v3": {"file": rel(RULES_V3), "sha256": sha256(RULES_V3)},
                      "en_state": {"file": rel(state), "sha256": sha256(state)}},
           "counts": {"events": len(rows), "terms": E._count(r["terms"]["status"] for r in rows),
                      "v3": E._count(r["v3_verdict"] for r in rows)},
           "events": rows, "seconds": round(time.time() - t0, 1)}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"{out['counts']}; saved {path} ({out['seconds']} s)")
    return 0


# ---------------------------------------------------------------------------- stage 2
def score_search(search: dict):
    """(rows, judged, unsure, scored_rows, score, groups) of the saved search against the frozen v1 / v2
    results and judge/L3h_final.csv; shared by ``score`` and ``rescore``."""
    with open(EVAL_V1, encoding="utf-8") as f:
        v1 = {e["event_id"]: e for e in json.load(f)["events"]}
    with open(EVAL_V2, encoding="utf-8") as f:
        v2 = {e["event_id"]: e for e in json.load(f)["events_v2"]}
    with open(L3H_FINAL, encoding="utf-8-sig") as f:
        judged = list(csv.DictReader(f))
    human, unsure = V3.human_judgments(judged)
    ids = {e["event_id"] for e in search["events"]}
    if {r["사건_id"] for r in judged} != ids:
        raise SystemExit("L3h_final.csv events differ from the search file")
    rows, mismatch = [], []
    for s in search["events"]:
        a, b = v1[s["event_id"]], v2[s["event_id"]]
        if a["keys"] != s["keys"] or b["keys"] != s["keys"] or a["surge_time_utc"] != s["surge_time_utc"] \
                or iso(b["surge_time"]) != s["surge_time_utc"]:
            mismatch.append(s["event_id"])
        rows.append({"event_id": s["event_id"], "label": s["label"], "keys": s["keys"], "outlets": s["outlets"],
                     "human": human.get(s["event_id"], V3.UNSURE if s["event_id"] in unsure else None),
                     "v1": V3.verdict_class(a["class"]), "v1_class": a["class"],
                     "v2": V3.verdict_class(b["class"]), "v2_class": b["class"],
                     "v3": s["v3_verdict"], "v3_note": s["v3_note"], "v3_terms": s["terms"].get("terms"),
                     "v3_count": (s["search"] or {}).get("count"), "v3_count_label": (s["search"] or {}).get("count_label")})
    if mismatch:
        raise SystemExit(f"frozen v1/v2 events do not match: {mismatch}")
    scored_rows = [r for r in rows if r["human"] in (V3.COVERED, V3.NOT_COVERED)]
    sc = V3.score(scored_rows)
    groups = {g: {"scored": sum(1 for r in scored_rows if V3.in_group(r["label"], g)),
                  "human_covered": sum(1 for r in scored_rows if V3.in_group(r["label"], g) and r["human"] == V3.COVERED)}
              for g, _ in V3.GROUPS}
    return rows, judged, unsure, scored_rows, sc, groups


def stage_score() -> int:
    t0 = time.time()
    done = glob.glob(os.path.join(RES, "eval_v3_*.json"))
    if done:
        raise SystemExit(f"already scored ({done[0]}); v3 is scored once")
    path = search_path()
    if not os.path.exists(path):
        raise SystemExit("run the search stage first")
    with open(path, encoding="utf-8") as f:
        search = json.load(f)
    rows, judged, unsure, scored_rows, sc, groups = score_search(search)
    today = datetime.now(timezone.utc).date()
    out = {"post_hoc": True, "command": " ".join([os.path.basename(sys.executable)] + sys.argv),
           "run_at_utc": iso(time.time()), "scored_once": True,
           "order": "search file saved before this run; L3h_final.csv first read by this run",
           "prompt_note": PROMPT_NOTE, "search_note": SEARCH_NOTE, "latin_note": LATIN_NOTE, "llm": search["llm"], "min_articles": search["min_articles"],
           "inputs": {"L3h_final": {"file": rel(L3H_FINAL), "sha256": sha256(L3H_FINAL), "rows": len(judged)},
                      "search": {"file": rel(path), "sha256": sha256(path), "run_at_utc": search["run_at_utc"]},
                      "eval_v1": {"file": rel(EVAL_V1), "sha256": sha256(EVAL_V1)},
                      "eval_v2": {"file": rel(EVAL_V2), "sha256": sha256(EVAL_V2)},
                      "rules_v3": {"file": rel(RULES_V3), "sha256": sha256(RULES_V3)},
                      "sample": search["inputs"]["sample"]},
           "excluded_unsure": unsure, "groups": groups, "score": sc,
           "v3_notes": E._count(r["v3_note"] for r in scored_rows), "rows": rows, "seconds": round(time.time() - t0, 1)}
    base = os.path.join(RES, f"eval_v3_{today}")
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    with open(base + ".md", "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(markdown(out)) + "\n")
    cols = ["구분", "사건_id", "사람_판정", "v1_판정", "v1_분류", "v2_판정", "v2_분류", "v3_판정", "v3_검색어", "v3_건수", "v3_비고", "키"]
    E.write_csv(os.path.join(JUDGE, "L3h_scored.csv"), [{
        "구분": r["label"], "사건_id": r["event_id"], "사람_판정": r["human"] + (" (채점 제외)" if r["human"] == V3.UNSURE else ""),
        "v1_판정": r["v1"], "v1_분류": r["v1_class"], "v2_판정": r["v2"], "v2_분류": r["v2_class"], "v3_판정": r["v3"],
        "v3_검색어": " / ".join(r["v3_terms"] or []), "v3_건수": "" if r["v3_count"] is None else r["v3_count_label"],
        "v3_비고": r["v3_note"], "키": " | ".join(r["keys"])} for r in rows], cols)
    for m in ("v1", "v2", "v3"):
        print(m, {g: {k: sc[m][g][k] for k in ("n", "tp", "fn", "fp", "tn")} for g, _ in V3.GROUPS})
    print(f"saved {base}.json, {base}.md, judge/L3h_scored.csv")
    return 0


# ---------------------------------------------------------------------------- reproduce
def stage_rescore(search_file: str | None = None, cache_file: str = LLM_CACHE_COPY, eval_file: str | None = None) -> int:
    """Score again from committed files only (see the module docstring); prints the checks, writes nothing."""
    from trendpulse.gkg_l3h import parse_utc
    from trendpulse.gkg_llm import event_ident
    path = search_file or search_path()
    found = sorted(glob.glob(os.path.join(RES, "eval_v3_*.json")))
    eval_file = eval_file or (found[0] if found else None)
    if eval_file is None or not os.path.exists(path) or not os.path.exists(cache_file):
        raise SystemExit(f"need {rel(path)}, {rel(cache_file)} and experiments/results/gkg/live/eval_v3_*.json")
    with open(path, encoding="utf-8") as f:
        search = json.load(f)
    with open(cache_file, encoding="utf-8") as f:
        cache = json.load(f)
    with open(eval_file, encoding="utf-8") as f:
        frozen = json.load(f)
    problems = []
    with open(path, "rb") as f:
        lf = f.read().replace(b"\r\n", b"\n")
    # the search file was hashed as a Windows CRLF working copy; git stores it with LF (.gitattributes)
    eol = {"LF": hashlib.sha256(lf).hexdigest(), "CRLF": hashlib.sha256(lf.replace(b"\n", b"\r\n")).hexdigest()}
    match = [k for k, v in eol.items() if v == frozen["inputs"]["search"]["sha256"]]
    if not match:
        problems.append(f"{rel(path)} sha256 differs from the one in {rel(eval_file)} (LF and CRLF both checked)")
    version = search["llm"]["prompt_version"]
    for e in search["events"]:
        ck = f"{version}|{event_ident(e['keys'], parse_utc(e['surge_time_utc']))}"
        c = cache.get(ck)
        if c is None:
            problems.append(f"{e['event_id']}: no cache entry {ck}")
        elif (c.get("status"), c.get("terms")) != (e["terms"].get("status"), e["terms"].get("terms")):
            problems.append(f"{e['event_id']}: cached terms {c.get('terms')} != saved {e['terms'].get('terms')}")
        v, note = V3.verdict_v3(e["terms"], e["search"], search["min_articles"])
        if (v, note) != (e["v3_verdict"], e["v3_note"]):
            problems.append(f"{e['event_id']}: verdict {v} ({note}) != saved {e['v3_verdict']} ({e['v3_note']})")
        e["v3_verdict"], e["v3_note"] = v, note          # score with the recomputed verdicts
    rows, judged, unsure, scored_rows, sc, groups = score_search(search)
    if sc != frozen["score"]:
        problems.append(f"score differs from {rel(eval_file)}")
    if unsure != frozen["excluded_unsure"] or groups != frozen["groups"]:
        problems.append("excluded / group counts differ")
    print(f"search {rel(path)} ({len(search['events'])} events, sha256 matches with {'/'.join(match) or 'none'} line endings), cache {rel(cache_file)} ({len(cache)} entries, "
          f"prompt {version}), human {rel(L3H_FINAL)} ({len(judged)} rows, excluded {unsure})")
    print("| method | group | n | TP | FN | FP | TN | recall | specificity | accuracy |")
    for m in ("v1", "v2", "v3"):
        for g, lab in V3.GROUPS:
            c = sc[m][g]
            print(f"| {m} | {lab} | {c['n']} | {c['tp']} | {c['fn']} | {c['fp']} | {c['tn']} | "
                  f"{pct(c['recall'])} | {pct(c['specificity'])} | {pct(c['accuracy'])} |")
    if problems:
        print("MISMATCH:\n  " + "\n  ".join(problems))
        return 1
    print(f"OK: identical to {rel(eval_file)} (terms = cache, verdicts recomputed, scores equal)")
    return 0


def pct(x):
    return "–" if x is None else f"{100 * x:.1f}%"


def markdown(o: dict) -> list[str]:
    sc, inp = o["score"], o["inputs"]
    names = {"v1": "v1 이름 일치", "v2": "v2 장소+테마 [사후]", "v3": "v3 LLM 검색어 + Google 뉴스 [사후]"}
    L = [f"# 사후 분석 v3: 사람만 판정한 표본(L3h) 채점 ({o['run_at_utc'][:10]})", "",
         "**사후 분석.** 규칙 rules/live_rules_posthoc_v3.yaml(커밋 abd3ca0)에 따라 1회 채점했다. 파라미터를 바꿔 다시 돌리지 않았다. "
         "검색어 생성과 Google 뉴스 검색 결과를 먼저 저장한 뒤 사람 판정 파일을 읽었다.", "",
         f"**프롬프트 변경.** {o['prompt_note']}", "", f"**검색 재시도.** {o['search_note']}", "",
         f"**영문 약어.** {o['latin_note']}", "",
         f"- 명령: `{o['command']}` · {o['run_at_utc']} · {o['seconds']} s",
         f"- 정답: judge/L3h_final.csv `{inp['L3h_final']['sha256'][:16]}…` ({inp['L3h_final']['rows']}행, 사람만 판정, 네이버 뉴스 검색). "
         f"'애매' {len(o['excluded_unsure'])}건 제외: {', '.join(o['excluded_unsure']) or '없음'}",
         f"- v3 검색: {inp['search']['file']} `{inp['search']['sha256'][:16]}…` ({inp['search']['run_at_utc']}), "
         f"모델 {o['llm']['model']} ({o['llm']['base_url']}), 프롬프트 {o['llm']['prompt_version']}, 1건 이상이면 보도 있음",
         f"- v1: eval_2026-11-30.json `{inp['eval_v1']['sha256'][:16]}…`, v2: eval_v2_2026-11-30.json `{inp['eval_v2']['sha256'][:16]}…` "
         "(고정된 결과를 그대로 사용, 다시 계산하지 않음)",
         f"- 채점 대상: 전체 {o['groups']['all']['scored']}건(사람 '보도 있음' {o['groups']['all']['human_covered']}건), "
         f"주요 {o['groups']['major']['scored']}건({o['groups']['major']['human_covered']}), "
         f"나머지 {o['groups']['rest']['scored']}건({o['groups']['rest']['human_covered']})",
         f"- v3 비고: {o['v3_notes']} (llm_failed = 유효한 검색어 없음 → 보도 없음, search_failed = 채점 제외)", "",
         "## 요약", "", "| 방식 | 구분 | n | TP | FN | FP | TN | 재현율 | 특이도 | 정확도 |",
         "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m in ("v1", "v2", "v3"):
        for g, lab in V3.GROUPS:
            c = sc[m][g]
            L.append(f"| {names[m]} | {lab} | {c['n']} | {c['tp']} | {c['fn']} | {c['fp']} | {c['tn']} | "
                     f"{pct(c['recall'])} | {pct(c['specificity'])} | {pct(c['accuracy'])} |")
    L += ["", "재현율 = 사람이 '보도 있음'으로 본 사건 중 그 방식도 '보도 있음'인 비율, 특이도 = 사람이 '보도 없음'으로 본 사건 중 "
          "그 방식도 '보도 없음'인 비율. 표본이 작아(주요·나머지 각 15건 안팎) 한두 건 차이로 수치가 크게 움직인다.", "",
          "## 혼동행렬", ""]
    for m in ("v1", "v2", "v3"):
        for g, lab in V3.GROUPS:
            c = sc[m][g]
            L += [f"#### {names[m]} · {lab} (n={c['n']})", "", f"| 사람 \\ {m} | 보도 있음 | 보도 없음 |", "|---|---:|---:|",
                  f"| 보도 있음 | {c['tp']} | {c['fn']} |", f"| 보도 없음 | {c['fp']} | {c['tn']} |", ""]
    L += ["## 행별 결과", "", "| 구분 | 사건 | 사람 | v1 | v2 | v3 | v3 검색어 | 건수 |", "|---|---|---|---|---|---|---|---:|"]
    for r in o["rows"]:
        L.append(f"| {r['label']} | {r['event_id']} | {r['human']} | {r['v1']} | {r['v2']} | {r['v3']} | "
                 f"{' / '.join(r['v3_terms'] or []) or r['v3_note']} | {r['v3_count_label'] or ''} |")
    L += ["", "행별 CSV: judge/L3h_scored.csv"]
    return L


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("search", "score", "rescore"):
        raise SystemExit(__doc__)
    os.chdir(REPO)
    sys.exit({"search": stage_search, "score": stage_score, "rescore": stage_rescore}[sys.argv[1]]())
