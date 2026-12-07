"""LLM connection check (step 14): provider chosen like trendpulse/gkg_agent.provider (LLM_* first, then
UPSTAGE_*, then offline), its name, base URL and model (never the key), and one "안녕" call (timeout 20 s, Gemini 60 s):
success, or the error message. On failure it stops there.

On success, --events N (default 5): N events whose 7-day Korean window is closed, from the frozen
experiments/results/gkg/live/eval_2026-11-30.json (most outlets first, then event id), titles rebuilt as in
scripts/gkg_l3h_sample.py (en state surge times + en slim files, 24 h, representative_articles, up to 5).
Korean search terms and a card summary are asked once per event (caches and LLM log in a temporary folder,
data/gdelt_live is not written); the results are printed and saved to
experiments/results/gkg/live/llm_check_events_<UTC time>.json. --events 0 skips this.

With --cards N: also build the live cards from the saved en / ko states (read only) into a temporary
folder, with the Solar terms + summaries and a Google News recheck of at most N events (caches and the
LLM log in that temporary folder; data/gdelt_live is not written), and save the counts to
experiments/results/gkg/live/llm_check_<UTC time>.json.

  python scripts/llm_check.py
  python scripts/llm_check.py --events 0 --cards 5
"""
from __future__ import annotations

import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.chdir(REPO)
from trendpulse.gkg_llm import SolarClient, leftover_llm_vars, llm_config  # noqa: E402

EVAL_JSON = os.path.join("experiments", "results", "gkg", "live", "eval_2026-11-30.json")


def sha256(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def events_check(n: int, cfg: dict) -> None:
    import json
    import shutil
    import tempfile
    from datetime import datetime, timezone
    from trendpulse import gkg_gap, gkg_truth
    from trendpulse.gkg_l3h import parse_utc
    from trendpulse.gkg_live import load_state
    from trendpulse.gkg_llm import CardLlm, now_iso, representative_articles
    t0 = time.time()
    with open(EVAL_JSON, encoding="utf-8") as f:
        events = json.load(f)["events"]
    closed = [e for e in events if e.get("window_closed")]
    picked = sorted(closed, key=lambda e: (-(e.get("outlets") or 0), e["event_id"]))[:n]
    print(f"\n[events] 창이 닫힌 사건 {len(closed)}개 중 {len(picked)}개 (보도 매체 수 많은 순)")
    state = os.path.join("data", "gdelt_live", "state", "en.pkl")
    en, _, _ = load_state(state)
    surge = gkg_gap.surge_times(en.new_events)
    keys = sorted({k for e in picked for k in e["keys"]})
    day = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")  # noqa: E731
    ts = [parse_utc(e["surge_time_utc"]) for e in picked]
    idx = gkg_truth.index_slim_articles(os.path.join("data", "gdelt_live", "en"), day(min(ts)), day(max(ts) + 86400), keys)
    tmp = tempfile.mkdtemp(prefix="llm_check_")
    rows = []
    try:
        llm = CardLlm.from_env(tmp)
        for e in picked:
            st = min(surge[k] for k in e["keys"])
            src = representative_articles(gkg_gap.event_articles(e["keys"], surge, idx, 24))
            tr = llm.korean_terms(e["keys"], st, src)
            sm = llm.card_summary(e["keys"], st, src)
            rows.append({"event_id": e["event_id"], "keys": e["keys"], "surge_time_utc": e["surge_time_utc"],
                         "surge_recomputed_utc": now_iso(st), "outlets": e.get("outlets"), "v1_class": e["class"],
                         "titles": [s["title"] for s in src],
                         "terms": {k: tr.get(k) for k in ("status", "terms", "error", "raw") if tr.get(k) is not None},
                         "summary": {k: sm.get(k) for k in ("status", "title", "lines", "cited", "error", "raw")
                                     if sm.get(k) is not None}})
            r = rows[-1]
            print(f"\n{e['event_id']}  {', '.join(e['keys'])}  surge {e['surge_time_utc']}  매체 {e.get('outlets')}")
            for s in src:
                print(f"  [{s['n']}] {s['title']}")
            t = r["terms"]
            print(f"  검색어: {t.get('terms') if t['status'] == 'ok' else t['status'] + ' - ' + str(t.get('error'))}")
            m = r["summary"]
            if m["status"] == "ok":
                print(f"  요약 제목: {m['title']}")
                for x in m["lines"]:
                    print(f"    {x}")
            else:
                print(f"  요약: {m['status']} - {m.get('error')}" + (f"\n    원문: {m['raw'][:200]}" if m.get("raw") else ""))
        log = []
        lp = os.path.join(tmp, "llm", "llm_log.jsonl")
        if os.path.exists(lp):
            with open(lp, encoding="utf-8") as f:
                log = [json.loads(x) for x in f]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out = {"command": " ".join([os.path.basename(sys.executable)] + sys.argv), "run_at_utc": now_iso(),
           "provider": cfg["name"], "base_url": cfg["base"], "model": cfg["model"],
           "selection": "window_closed events of eval_2026-11-30.json, outlets desc then event_id, first N",
           "inputs": {"eval": {"file": EVAL_JSON.replace(os.sep, "/"), "sha256": sha256(EVAL_JSON)},
                      "en_state": {"file": state.replace(os.sep, "/"), "sha256": sha256(state)}},
           "events": rows, "llm": llm.public(),
           "llm_log": [{k: x.get(k) for k in ("utc", "purpose", "event", "model", "response_model", "status", "error",
                                              "seconds", "usage")} for x in log],
           "seconds": round(time.time() - t0, 1)}
    path = os.path.join("experiments", "results", "gkg", "live",
                        f"llm_check_events_{out['run_at_utc'].replace(':', '').replace('-', '')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"\n[events] 검색어 {llm.stats['terms']}, 요약 {llm.stats['summary']}; saved {path} ({out['seconds']} s)")


def cards_check(n: int, call_ok: bool, model: str | None) -> None:
    import hashlib
    import json
    import shutil
    import tempfile
    from trendpulse import gkg_cards
    from trendpulse.gkg_eval import parse_stamp
    from trendpulse.gkg_live import load_state
    from trendpulse.gkg_llm import CardLlm, now_iso
    from trendpulse.gkg_recheck import Rechecker
    live = os.path.join("data", "gdelt_live")
    tmp = tempfile.mkdtemp(prefix="llm_check_")
    t0 = time.time()
    try:
        paths = {s: os.path.join(live, "state", f"{s}.pkl") for s in ("en", "ko")}
        (en, _, meta), (ko, _, _) = load_state(paths["en"]), load_state(paths["ko"])
        now = parse_stamp(meta["last_slot"]) + 900
        llm = CardLlm.from_env(tmp)
        rc = Rechecker(os.path.join(tmp, "recheck"), max_events=n, llm=llm)
        cards = gkg_cards.build_cards(en, ko, live, now, recheck=rc, llm=llm)
        log = []
        if os.path.exists(os.path.join(tmp, "llm", "llm_log.jsonl")):
            with open(os.path.join(tmp, "llm", "llm_log.jsonl"), encoding="utf-8") as f:
                log = [json.loads(x) for x in f]
        cs = cards["cards"]
        checked = [c["recheck"] for c in cs if c.get("recheck") and c["recheck"].get("status") == "ok"]
        out = {"command": " ".join([os.path.basename(sys.executable)] + sys.argv), "run_at_utc": now_iso(),
               "inputs": {k: hashlib.sha256(open(p, "rb").read()).hexdigest() for k, p in paths.items()},
               "data_end_utc": now_iso(now), "model": model, "hello_call_ok": call_ok,
               "cards": len(cs), "llm": cards.get("llm"),
               "summary_modes": {"llm": sum(1 for c in cs if c.get("summary_llm")),
                                 "offline": sum(1 for c in cs if not c.get("summary_llm"))},
               "summary_status": sorted({(c.get("summary_llm_status") or {}).get("status", "none") for c in cs}),
               "recheck_ok": len(checked),
               "recheck_term_sources": {s: sum(1 for r in checked if r.get("term_source") == s)
                                        for s in sorted({r.get("term_source") for r in checked})},
               "llm_log": [{k: e.get(k) for k in ("utc", "purpose", "event", "model", "status", "error", "seconds")}
                           for e in log],
               "seconds": round(time.time() - t0, 1)}
        os.makedirs(os.path.join("experiments", "results", "gkg", "live"), exist_ok=True)
        path = os.path.join("experiments", "results", "gkg", "live", f"llm_check_{out['run_at_utc'].replace(':', '').replace('-', '')}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f"cards {out['cards']}: 요약 LLM {out['summary_modes']['llm']} / 오프라인 {out['summary_modes']['offline']}, "
              f"재확인 {out['recheck_ok']}건 검색어 출처 {out['recheck_term_sources']}, LLM 호출 {len(log)}회 "
              f"{sorted({e.get('status') for e in log})}; saved {path}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--events", type=int, default=5, help="after a successful call: N closed events (0 = skip)")
    ap.add_argument("--cards", type=int, default=0, help="after a successful call: build cards read-only with N rechecks")
    args = ap.parse_args()
    for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "UPSTAGE_API_KEY", "UPSTAGE_BASE_URL", "UPSTAGE_MODEL"):
        print(f"{name}: {'있음' if os.environ.get(name, '').strip() else '없음'}")
    cfg = llm_config()
    if cfg is None:
        left = leftover_llm_vars()
        print("provider: 오프라인 (LLM_* 세 개 모두 또는 UPSTAGE_API_KEY 없음)" + (f"; 설정된 LLM_*: {', '.join(left)}" if left else ""))
        return 1
    if cfg.get("note"):
        print(f"참고: {cfg['note']}")
    print(f"provider: {cfg['name']} ({cfg['label']})\nbase URL: {cfg['base']}\nmodel: {cfg['model']}")
    c = SolarClient(cfg, None, "connection_check", budget_seconds=None)
    print(f"timeout: {c.timeout:g} s" + (f", reasoning_effort: {c.effort}" if c.effort else ""))
    t0 = time.time()
    r = c.chat("check", [{"role": "user", "content": "안녕"}], max_tokens=400)
    ok = r["status"] == "ok" and bool(r.get("content", "").strip())
    err = r.get("error") or ("빈 응답(content 없음)" if r["status"] == "ok" else None)
    print(f"'안녕' 호출: {'성공' if ok else '실패'} ({time.time() - t0:.1f} s)"
          + (f" - 응답: {r['content'].strip()[:80]!r}" if ok else f" - 오류: {err}"))
    if not ok:
        return 2
    if args.events:
        events_check(args.events, cfg)
    if args.cards:
        cards_check(args.cards, ok, cfg["model"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
