"""Solar connection check (step 14): which variables are set (never their values), provider and model,
leftover LLM_* variables, and one "안녕" call (20 s timeout). Prints only success / failure.

With --cards N: also build the live cards from the saved en / ko states (read only) into a temporary
folder, with the Solar terms + summaries and a Google News recheck of at most N events (caches and the
LLM log in that temporary folder; data/gdelt_live is not written), and save the counts to
experiments/results/gkg/live/llm_check_<UTC time>.json.

  python scripts/llm_check.py
  python scripts/llm_check.py --cards 5
"""
from __future__ import annotations

import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.chdir(REPO)
from trendpulse.gkg_llm import SolarClient, host_of, leftover_llm_vars, solar_config  # noqa: E402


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
    ap.add_argument("--cards", type=int, default=0, help="also build cards read-only with N rechecks")
    args = ap.parse_args()
    for name in ("UPSTAGE_API_KEY", "UPSTAGE_MODEL", "UPSTAGE_BASE_URL"):
        print(f"{name}: {'있음' if os.environ.get(name, '').strip() else '없음'}")
    left = leftover_llm_vars()
    print("LLM_* 남은 변수: " + (", ".join(left) + "  (gkg_agent.py 질문 답변은 LLM_* 를 먼저 씀)" if left else "없음"))
    cfg = solar_config()
    if cfg is None:
        print("provider: 없음 (UPSTAGE_API_KEY 없음) -> 오프라인")
        return 1
    print(f"provider: solar  model: {cfg['model']}  host: {host_of(cfg['base'])}")
    c = SolarClient(cfg, None, "connection_check", budget_seconds=None)
    t0 = time.time()
    r = c.chat("check", [{"role": "user", "content": "안녕"}], max_tokens=20)
    ok = r["status"] == "ok" and bool(r.get("content", "").strip())
    print(f"'안녕' 호출: {'성공' if ok else '실패'} ({time.time() - t0:.1f} s)" + ("" if ok else f" - {r.get('error')}"))
    if args.cards:
        cards_check(args.cards, ok, cfg["model"])
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
