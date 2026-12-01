"""Live dashboard cards and collection status (step 10).

build_cards() turns the live en / ko engine states into display cards with the step 6-9 rules:
  new-issue events of the en engine (GkgEngine.new_events, kind "first") whose surge_time is
  within the last CARD_DAYS days -> event grouping, Korean coverage gap and 4 classes
  (gkg_gap), disaster judgment (gkg_truth), name matching ko -> en (gkg_match), and the Google
  News recheck (gkg_recheck, none_within_7d events only, at most 50 per run, cards only).
build_status() summarizes collection: last update, expected next update, missing slots,
windows held by the 5% rule, cumulative articles.
write_json_atomic() writes data/gdelt_live/cards.json and status.json (tmp + replace).

Times in the files are UTC epoch seconds plus ISO strings; the page shows them in KST.
The class shown on a card is the L2 class; the Google News recheck never changes it.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone

from trendpulse import gkg_gap, gkg_match, gkg_truth

H, D = 3600, 86400
CARD_DAYS = 8              # events whose surge_time is in the last 8 days get a card (7-day window + 1)
V3_MIN_ARTICLES = 1           # rules/live_rules_posthoc_v3.yaml rule.min_articles
CLASS_KO = {"korea_first": "한국 먼저", "0-6h": "6시간 안", "6h-7d": "6시간~7일", "none_within_7d": "7일 안에 없음"}
KIND_KO = {"P": "인물", "O": "조직", "L": "장소"}


def iso(t) -> str | None:
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json_atomic(path: str, obj) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def day_str(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")


def data_slots(root: str, start: float, end: float) -> list[int]:
    """Epoch seconds of every slot in [start, end] that has a slim file (not .missing)."""
    out = []
    d = datetime.fromtimestamp(start, timezone.utc).date()
    last = datetime.fromtimestamp(end, timezone.utc).date()
    while d <= last:
        folder = os.path.join(root, "slim", d.isoformat())
        if os.path.isdir(folder):
            for n in os.listdir(folder):
                if n.endswith(".jsonl.gz") and len(n) == 13:
                    t = datetime(d.year, d.month, d.day, int(n[:2]), int(n[2:4]), tzinfo=timezone.utc).timestamp()
                    if start <= t <= end:
                        out.append(int(t))
        d += timedelta(days=1)
    return sorted(out)


def key_name(key: str) -> dict:
    kind, _, name = key.partition(":")
    return {"key": key, "kind": kind, "kind_ko": KIND_KO.get(kind, kind), "name": name}


def offline_summary(card: dict) -> str:
    """Summary without a language model: key names, a representative title and the numbers."""
    names = ", ".join(n["name"] for n in card["names"][:3])
    title = card["evidence"][0]["title"] if card["evidence"] else ""
    k = card["korean"]
    if k.get("estimated"):
        ko = f"한국 {k['status_ko']}"
    else:
        ko = (f"한국 보도 {k['class_ko']}" if k["class"] != "none_within_7d" else k["status_ko"])
    parts = [f"{names}: 해외 {card['outlets']}개 매체 {card['articles']}건"]
    if title:
        parts.append(f"대표 기사 “{title}”")
    parts.append(ko)
    if card["disaster"]:
        parts.append(f"재난 테마 {card['disaster_share']:.0%}")
    return ". ".join(parts) + "."


def llm_summary(card: dict, llm=None) -> dict | None:
    """LLM summary of the card (trendpulse/gkg_llm.py): {"provider", "model", "title", "lines", "cited"}
    built from card["sources"], or None (no LLM, failed call, broken JSON or a cited number that is not
    one of the sources) -> the offline summary is shown. The attempt's status is kept in summary_llm_status."""
    if llm is None:
        return None
    r = llm.card_summary(card["keys"], card["surge_time"], card.get("sources") or [])
    card["summary_llm_status"] = {k: r.get(k) for k in ("status", "error", "cached") if r.get(k) is not None}
    if r.get("status") != "ok":
        return None
    lab = getattr(llm, "label", None) or "Solar"
    return {"provider": lab, "model": r.get("model"), "title": r["title"], "lines": r["lines"],
            "cited": r["cited"], "label": f"LLM 요약({lab})"}


def korean_status(row: dict, now: float) -> dict:
    cls = row["class"]
    hours_since = (now - row["surge_time"]) / H
    window_open = now < row["surge_time"] + 7 * D
    if cls == "none_within_7d":
        status_ko = f"미보도 {int(hours_since)}시간째" if window_open else "7일 안에 없음"
    else:
        status_ko = f"{CLASS_KO[cls]} ({row['gap_hours']:+.1f}시간)"
    return {"class": cls, "class_ko": CLASS_KO[cls], "status_ko": status_ko, "gap_hours": row["gap_hours"],
            "first_covered_utc": row["first_covered_utc"], "ko_keys": row["ko_keys"],
            "name_unmatched": not row["ko_keys"], "hours_since_surge": hours_since, "window_open": window_open,
            "baseline_b": row["baseline_b"], "threshold": row["threshold"], "bin_counts": row["bin_counts"]}


def korean_status_v2(v2: dict, row: dict, now: float) -> dict:
    """Card status from the post-hoc v2 (place + theme) judgment, labelled as an estimate (추정)."""
    cls = v2["class"]
    hours_since = (now - row["surge_time"]) / H
    window_open = now < row["surge_time"] + 7 * D
    if cls == "none_within_7d":
        status_ko = f"미보도 추정 {int(hours_since)}시간째" if window_open else "7일 안에 없음 (추정)"
    else:
        status_ko = f"보도 추정 · {CLASS_KO[cls]} ({v2['gap_hours']:+.1f}시간)"
    return {"class": cls, "class_ko": CLASS_KO[cls], "status_ko": status_ko, "estimated": True, "rule": "posthoc_v2",
            "gap_hours": v2["gap_hours"], "first_covered_utc": iso(v2["first_covered_time"]),
            "ko_keys": row["ko_keys"], "name_unmatched": not row["ko_keys"], "hours_since_surge": hours_since,
            "window_open": window_open, "baseline_b": v2["baseline_b"], "threshold": v2["threshold"],
            "bin_counts": v2["bin_counts"]}


def korean_status_v3(rc: dict | None, shown: dict) -> dict:
    """Card status from post-hoc v3 (LLM Korean terms + Google News Korea period search, scored on the
    human-only sample L3h: recall 89%, specificity 73%, n=29). Only a recheck that used LLM terms is v3;
    otherwise the shown v2 (or v1) status stays, marked as waiting for the v3 check."""
    if rc and rc.get("status") == "ok" and rc.get("term_source") == "llm":
        n = rc.get("count") or 0
        covered = n >= V3_MIN_ARTICLES
        return {"class": "covered" if covered else "none_within_7d", "class_ko": "보도" if covered else "미보도",
                "status_ko": f"보도 추정 (Google 뉴스 {rc.get('count_label') or n}건)" if covered else "미보도 추정",
                "estimated": True, "rule": "posthoc_v3", "count": n, "count_label": rc.get("count_label"),
                "terms": rc.get("terms"), "window_open": rc.get("window_open"), "checked_at": rc.get("checked_at")}
    return dict(shown, status_ko=shown["status_ko"] + " · Google 뉴스 확인 전", v3_pending=True)


def v2_judgments(prep: dict, live_root: str, now: float) -> dict:
    """{event_id: v2 result} for the prepared events (rules/live_rules_posthoc_v2.yaml). The theme
    document frequencies of the fixed idf corpus are computed once and cached in
    <live_root>/theme_df_<start>_<end>.json."""
    from trendpulse import gkg_gap_v2
    rules = gkg_gap_v2.load_rules()
    a, b = rules["idf_range"]
    n_docs, df = gkg_gap_v2.load_or_build_df(os.path.join(live_root, "en"), a, b,
                                             os.path.join(live_root, f"theme_df_{a}_{b}.json"))
    ko_arts = gkg_gap_v2.read_ko_articles(os.path.join(live_root, "ko"), day_str(prep["first"] - 8 * D), day_str(now))
    return gkg_gap_v2.event_coverage(prep["rows"], prep["surge"], prep["en_idx"], ko_arts, prep["ko_slots"], df,
                                     n_docs, rules, prep["gap_rules"])


def prepare_events(en_engine, ko_engine, live_root: str, events: list[dict], now: float) -> dict:
    """Steps 6-8 for the given en new-issue events (kind "first"): event grouping, Korean coverage
    and class (gkg_gap.compute_gaps), event articles, disaster share and overseas outlets.
    Shared by the cards and the evaluation (scripts/gkg_eval.py). Returns rows (gkg_gap rows plus
    ``articles``, ``outlets``, ``disaster``, ``disaster_share``), the article indexes and the matches."""
    gap_rules, truth_rules = gkg_gap.load_rules(), gkg_truth.load_rules()
    surge = gkg_gap.surge_times(en_engine.new_events)
    keys = sorted({ev["key"] for ev in events})
    out = {"rows": [], "surge": surge, "keys": keys, "en_idx": {}, "ko_idx": {}, "matches": {}, "event_arts": {},
           "gap_rules": gap_rules, "truth_rules": truth_rules}
    if not keys:
        return out
    first = min(surge[k] for k in keys)
    en_root, ko_root = os.path.join(live_root, "en"), os.path.join(live_root, "ko")
    en_idx = gkg_truth.index_slim_articles(en_root, day_str(first), day_str(now), keys)
    # name matching: every key the ko engine has seen -> the event keys
    ko_window = ko_engine.windows.get(("720h", "exact")) or next(iter(ko_engine.windows.values()))
    matches = gkg_match.match_keys(dict.fromkeys(ko_window._v, 1), dict.fromkeys(keys, 1))
    matched = {k: m for k, m in matches.items() if m["en"]}
    ko_idx = gkg_truth.index_slim_articles(ko_root, day_str(first - 8 * D), day_str(now), list(matched))
    ko_articles = {k: [(a[0], a[1]) for a in v] for k, v in ko_idx.items()}
    slots = data_slots(ko_root, first - 8 * D, now)
    rows = gkg_gap.compute_gaps(events, {k: [(a[0], a[1]) for a in v] for k, v in en_idx.items()},
                                ko_articles, matched, slots, gap_rules)
    for r in rows:
        arts = gkg_gap.event_articles(r["keys"], surge, en_idx, gap_rules["url_window_hours"])
        share = gkg_truth.disaster_share(arts, truth_rules["prefixes"], truth_rules.get("exclude_themes", ()))
        out["event_arts"][r["event_id"]] = arts
        r.update(articles=len(arts), outlets=len({a[4] for a in arts if a[4]}), disaster_share=share,
                 disaster=share >= truth_rules["share_min"])
    out.update(rows=rows, en_idx=en_idx, ko_idx=ko_idx, matches=matched, ko_slots=slots, first=first)
    return out


def build_cards(en_engine, ko_engine, live_root: str, now: float | None = None, *, recheck=None,
                card_days: float = CARD_DAYS, use_v2: bool = True, llm=None) -> dict:
    """Cards for recent new-issue events. ``recheck``: a gkg_recheck.Rechecker or None (skip).
    ``llm``: a gkg_llm.CardLlm or None (offline summaries; the recheck uses its own ``llm``)."""
    from trendpulse.gkg_llm import representative_articles
    now = time.time() if now is None else now
    t0 = time.time()
    recent = [ev for ev in en_engine.new_events if ev.get("kind") == "first" and ev["t"] >= now - card_days * D]
    if not recent:
        return {"built_utc": iso(now), "cards": [], "events": 0, "seconds": round(time.time() - t0, 1),
                "note": "no new-issue events in the last %g days" % card_days}
    prep = prepare_events(en_engine, ko_engine, live_root, recent, now)
    rows = prep["rows"]
    v2, v2_error = {}, None
    if use_v2:
        try:
            v2 = v2_judgments(prep, live_root, now)
        except Exception as e:  # noqa: BLE001 - fall back to the v1 (name) status, recorded on the payload
            v2_error = f"{type(e).__name__}: {e}"[:300]
    # Google News recheck (v3) of every card event, most overseas outlets first (the run's call and time
    # limits go to the major events; the rest are checked on later runs)
    sources = {r["event_id"]: representative_articles(prep["event_arts"][r["event_id"]]) for r in rows}
    shown = [{**r, "sources": sources[r["event_id"]]} for r in rows]
    shown.sort(key=lambda r: (-(r.get("outlets") or 0), -r["surge_time"], r["event_id"]))
    checks = recheck.run(shown, all_classes=True) if recheck is not None else {}
    cards = []
    for r in rows:
        arts = prep["event_arts"][r["event_id"]]
        share = r["disaster_share"]
        truth_rules = prep["truth_rules"]
        evidence = [{"title": a[5], "domain": a[4], "url": a[1], "utc": iso(a[0])} for a in arts if a[1]][:3]
        card = {"event_id": r["event_id"], "keys": r["keys"], "names": [key_name(k) for k in r["keys"]],
                "surge_time": r["surge_time"], "surge_utc": r["surge_time_utc"],
                "disaster": share >= truth_rules["share_min"], "disaster_share": share,
                "articles": len(arts), "outlets": len({a[4] for a in arts if a[4]}),
                "korean": korean_status(r, now), "recheck": checks.get(r["event_id"]), "evidence": evidence,
                "sources": sources[r["event_id"]]}
        x = v2.get(r["event_id"])
        card["korean_v1"] = card["korean"]
        if x is not None:
            card["korean_v2"] = korean_status_v2(x, r, now)
        card["korean"] = korean_status_v3(card["recheck"], card.get("korean_v2") or card["korean_v1"])
        rc = card["recheck"] or {}
        card["basis"] = {"v1_name_match": bool(r["ko_keys"]), "v1_class": r["class"], "v1_ko_keys": r["ko_keys"],
                         "v2_place_theme_articles": x["match"]["window_by_v2_rule"] if x else None,
                         "v2_name_articles": x["match"]["window_by_v1_names"] if x else None,
                         "v2_signature": x["signature"] if x else None,
                         "v2_class": x["class"] if x else None,
                         "v2_status_ko": card["korean_v2"]["status_ko"] if x else None,
                         "v1_status_ko": card["korean_v1"]["status_ko"],
                         "recheck_count": rc.get("count") if rc.get("status") == "ok" else None,
                         "recheck_status": rc.get("status"), "recheck_term_source": rc.get("term_source")}
        card["summary_offline"] = offline_summary(card)
        cards.append(card)
    cards.sort(key=lambda c: (c["korean"]["class"] != "none_within_7d", -c["surge_time"], c["event_id"]))
    for card in cards:                    # display order: the per-run LLM call limit goes to the top cards first
        card["summary_llm"] = llm_summary(card, llm)
        x = card["summary_llm"]
        card["summary"] = "\n".join([x["title"], *x["lines"]]) if x else card["summary_offline"]
    return {"built_utc": iso(now), "cards": cards, "events": len(cards),
            "llm": llm.public() if llm is not None else None,
            "korean_rule": "posthoc_v3 (LLM terms + Google News)",
            "fallback_rule": "posthoc_v2 (estimate)" if v2 else "v1 names", "v2_error": v2_error,  # fallback: shown until the v3 check
            "summary": gkg_gap.summarize(rows), "seconds": round(time.time() - t0, 1)}


def coverage_counts(engine) -> dict:
    """Slots since the stream start: expected, with articles, missing (from SlotCoverage)."""
    p = engine.coverage.present
    have = sum(p)
    return {"expected": len(p), "with_articles": have, "missing": len(p) - have,
            "missing_ratio": (len(p) - have) / len(p) if p else 0.0}


JUDGED_STREAM = "en"       # only the en engine's judgments (new issues, 5% rule) feed the cards


def build_status(engines: dict, metas: dict, reports: dict | None = None, now: float | None = None,
                 interval_minutes: int = 15, cards: dict | None = None) -> dict:
    """Missing slots = server 404 (.missing) out of the slots processed. Slots that have a file but no
    article are listed separately (empty_slots): the ko stream has many at night (Korean time), and
    SlotCoverage counts them as missing, so the 5% rule is reported for the judged en engine only."""
    now = time.time() if now is None else now
    streams, held = {}, []
    for name, eng in engines.items():
        meta = metas.get(name, {})
        last = meta.get("last_slot")
        t = datetime.strptime(last, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp() if last else None
        gaps = eng.gaps(t) if t is not None else {}
        if name == JUDGED_STREAM:
            for w, g in gaps.items():
                if g["insufficient"]:
                    held.append({"stream": name, "window": w, "missing_ratio": g["missing_ratio"]})
        fed, miss = meta.get("slots_fed") or 0, meta.get("slots_missing") or 0
        cov = coverage_counts(eng)
        streams[name] = {"last_slot": last, "last_slot_utc": iso(t), "articles_total": eng.articles,
                         "slots_fed": fed, "slots_missing_404": miss, "slots_processed": fed + miss,
                         "missing_ratio_404": miss / (fed + miss) if fed + miss else 0.0,
                         "empty_slots": max(0, cov["missing"] - miss), "coverage": cov, "gaps": gaps,
                         "gaps_used_for_judgments": name == JUDGED_STREAM, "run": (reports or {}).get(name)}
    status = {"updated_utc": iso(now), "updated": now, "interval_minutes": interval_minutes,
              "next_expected_utc": iso(now + interval_minutes * 60), "streams": streams, "held_by_5pct_rule": held,
              "note": "next update assumes scripts/gkg_live_update.py runs every 15 minutes (no scheduler set up yet)"}
    if cards is not None:
        status["cards"] = {"events": cards["events"], "built_utc": cards["built_utc"], "seconds": cards["seconds"],
                           "uncovered": sum(c["korean"]["class"] == "none_within_7d" for c in cards["cards"])}
    return status


def demo_payload(now: float | None = None) -> tuple[dict, dict]:
    """Made-up cards and status for checking the screen (app_gkg.py --live --demo). Not real data."""
    now = time.time() if now is None else now
    ex = [{"title": f"DEMO 예시 기사 {i}", "domain": "example.com", "url": f"https://example.com/demo/{i}",
           "utc": iso(now - 5 * H + i * 600)} for i in range(1, 4)]

    def card(eid, keys, hours_ago, cls, gap, disaster, outlets, articles, recheck):
        r = {"surge_time": now - hours_ago * H, "class": cls, "gap_hours": gap,
             "first_covered_utc": None if gap is None else iso(now - hours_ago * H + gap * H),
             "ko_keys": [] if eid == "E0004" else ["P:demo"], "baseline_b": 0.0, "threshold": 1,
             "bin_counts": [0] * 8}
        c = {"event_id": eid, "keys": keys, "names": [key_name(k) for k in keys], "surge_time": r["surge_time"],
             "surge_utc": iso(r["surge_time"]), "disaster": disaster, "disaster_share": 0.62 if disaster else 0.04,
             "articles": articles, "outlets": outlets, "korean": korean_status(r, now), "recheck": recheck,
             "evidence": ex, "summary_llm": None}
        v2 = {"class": cls, "gap_hours": gap, "baseline_b": 0.0, "threshold": 1, "bin_counts": [0] * 8,
              "first_covered_time": None if gap is None else now - hours_ago * H + gap * H}
        c["korean_v1"], c["korean_v2"] = c["korean"], korean_status_v2(v2, r, now)
        c["korean"] = korean_status_v3(recheck, c["korean_v2"])
        c["basis"] = {"v1_name_match": bool(r["ko_keys"]), "v1_class": "none_within_7d", "v1_ko_keys": r["ko_keys"],
                      "v1_status_ko": c["korean_v1"]["status_ko"], "v2_class": cls, "v2_status_ko": c["korean_v2"]["status_ko"],
                      "recheck_term_source": (recheck or {}).get("term_source"),
                      "v2_place_theme_articles": 0 if cls == "none_within_7d" else 4, "v2_name_articles": 0,
                      "v2_signature": {"places": ["city:4|demo city|XX"], "themes": ["DEMO_THEME"], "country_only": False},
                      "recheck_count": (recheck or {}).get("count"), "recheck_status": (recheck or {}).get("status")}
        c["summary"] = offline_summary(c)
        return c

    rc_ok = {"status": "ok", "term": "예시 검색어", "terms": ["예시 검색어"], "term_source": "llm", "count": 3,
             "count_label": "3", "articles": []}
    rc_zero = {"status": "ok", "term": "데모 검색어", "terms": ["데모 검색어"], "term_source": "llm", "count": 0,
               "count_label": "0", "articles": []}
    cards = [card("E0001", ["L:demo city, demo country", "O:demo relief agency"], 30, "none_within_7d", None, True, 64,
                  120, rc_ok),
             card("E0002", ["P:demo person"], 10, "none_within_7d", None, False, 12, 35,
                  {"status": "check_failed", "term": "demo person"}),
             card("E0003", ["O:demo company"], 50, "6h-7d", 20.5, False, 9, 28, rc_zero),
             card("E0004", ["P:demo minister"], 70, "0-6h", 2.0, False, 15, 40, None),
             card("E0005", ["L:demo island"], 26, "korea_first", -3.0, True, 7, 22, None)]
    cards.sort(key=lambda c: (c["korean"]["class"] != "none_within_7d", -c["surge_time"]))
    payload = {"built_utc": iso(now), "cards": cards, "events": len(cards), "seconds": 0.0, "demo": True}
    gaps = {w: {"missing_ratio": r, "expected_slots": n, "insufficient": r > 0.05}
            for w, r, n in (("72h", 0.01, 288), ("168h", 0.07, 672), ("720h", 0.02, 2880))}
    streams = {s: {"last_slot": None, "last_slot_utc": iso(now - 20 * 60), "articles_total": n,
                   "slots_fed": 2880 - m, "slots_missing_404": m, "slots_processed": 2880, "missing_ratio_404": m / 2880,
                   "empty_slots": e, "coverage": {"expected": 2880, "with_articles": 2880 - m - e, "missing": m + e,
                                                  "missing_ratio": (m + e) / 2880},
                   "gaps": gaps, "gaps_used_for_judgments": s == "en"}
               for s, n, m, e in (("en", 2_400_000, 30, 0), ("ko", 95_000, 58, 190))}
    status = {"updated_utc": iso(now - 5 * 60), "updated": now - 5 * 60, "interval_minutes": 15,
              "next_expected_utc": iso(now + 10 * 60), "streams": streams,
              "held_by_5pct_rule": [{"stream": "en", "window": "168h", "missing_ratio": 0.07}],
              "cards": {"events": len(cards), "uncovered": 2, "built_utc": iso(now), "seconds": 0.0}, "demo": True}
    return payload, status
