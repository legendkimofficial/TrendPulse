"""Live dashboard cards and collection status (step 10; service path trimmed 2026-12-01).

build_cards() turns the live en engine state into display cards:
  new-issue events of the en engine (GkgEngine.new_events, kind "first") whose surge_time is within the
  last CARD_DAYS days -> event grouping and event articles (gkg_gap, en slim files) -> Google News Korea
  period search (gkg_recheck: LLM Korean terms, Wikidata term only when the event has no valid LLM term)
  -> Korean status 보도 추정 / 미보도 추정 / 확인 실패 / 확인 중 and the time from the surge to the first
  Google News article (post-hoc v3).
The service does not call the evaluation modules (gkg_gap_v2, gkg_match, gkg_truth, gkg_eval*): no v1 name
matching, no v2 place + theme estimate, no disaster share and no GDELT-Korean time classes on the cards.
prepare_events() keeps those steps for the evaluation scripts only.
build_status() summarizes collection: last update, expected next update, missing slots,
windows held by the 5% rule, cumulative articles.
write_json_atomic() writes data/gdelt_live/cards.json and status.json (tmp + replace).

Times in the files are UTC epoch seconds plus ISO strings; the page shows them in KST.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone

from trendpulse import gkg_gap, gkg_io     # evaluation-only imports (gkg_match, gkg_truth) are inside prepare_events

H, D = 3600, 86400
CARD_DAYS = 8              # events whose surge_time is in the last 8 days get a card (7-day window + 1)
V3_MIN_ARTICLES = 1           # rules/live_rules_posthoc_v3.yaml rule.min_articles
EVENT_WINDOW_HOURS = 24       # demo only; real cards take rules v1.2 event_grouping.url_window_hours (24)
JUDGED_TERM_SOURCES = ("llm", "wikidata_ko")   # Korean search terms; English-name searches are not judged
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


def overseas_text(card: dict) -> str:
    """Overseas article / outlet counts with their range: the event articles (rules v1.2 event.articles,
    each key's surge .. + 24 h; also used by the major-event screen and the L3h sample), not the engine's
    72 h counts. "(집계 중)" while the 24 h after the surge have not passed yet."""
    pending = " (집계 중)" if not card.get("window_24h_complete", True) else ""
    if not card["articles"]:
        return "급부상 후 해외 기사 없음" + pending
    hours = card.get("articles_window_hours") or EVENT_WINDOW_HOURS
    return f"해외 {card['outlets']}개 매체 {card['articles']}건(급부상 후 {hours:g}시간 기준){pending}"


def offline_summary(card: dict) -> str:
    """Summary without a language model: key names, a representative title and the Korean status."""
    names = ", ".join(n["name"] for n in card["names"][:3])
    title = card["evidence"][0]["title"] if card["evidence"] else ""
    k = card["korean"]
    parts = [f"{names}: {overseas_text(card)}"]
    if title:
        parts.append(f"대표 기사 “{title}”")
    parts.append(f"한국 {k['status_ko']}" + (f", {k['time_ko']}" if k.get("time_ko") else ""))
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


def first_article_text(hours: float) -> str:
    """Hours from the surge to the first Korean article on Google News. The search window starts 1 day
    before the surge; a first article before the surge gets no number (it may be earlier coverage of the
    same topic or a late surge detection; not checked), so no Korean delay is shown for it."""
    if hours < 0:
        return "급부상 전부터 관련 기사 있음"
    n = int(hours)
    return "급부상 후 1시간 안에 첫 한국 기사" if n == 0 else f"급부상 후 {n}시간 뒤 첫 한국 기사"


def korean_status(rc: dict | None, surge_time: float, now: float) -> dict:
    """Korean coverage shown on a card, from the Google News Korea period search (gkg_recheck; LLM Korean
    terms, Wikidata term when the event has no valid LLM term) - post-hoc v3, scored on the human-only
    sample L3h with LLM terms: recall 89%, specificity 73%, n=29.
    class: covered (>= V3_MIN_ARTICLES articles in surge - 1 day .. surge + 7 days), uncovered, check_failed,
    checking (no search result yet, or a search with an English name: term_source other than llm /
    wikidata_ko - no_ko_label, no_entity, lookup_failed - is not judged). time_ko is measured on Google
    News (first article pubDate), never on the GDELT Korean articles."""
    hours = (now - surge_time) / H
    window_open = now < surge_time + 7 * D
    out = {"rule": "posthoc_v3", "estimated": True, "hours_since_surge": hours, "window_open": window_open,
           "time_ko": None, "term_source": (rc or {}).get("term_source")}
    status = (rc or {}).get("status")
    if rc and status in ("ok", "check_failed") and rc.get("term_source") not in JUDGED_TERM_SOURCES:
        out.update({"class": "checking", "status_ko": "확인 중", "waiting": "english_name_search"})
        return out
    if status == "ok":
        n = rc.get("count") or 0
        out.update(count=n, count_label=rc.get("count_label"), terms=rc.get("terms") or [rc.get("term")],
                   checked_at=rc.get("checked_at"))
        if n >= V3_MIN_ARTICLES:
            pubs = [a["pub_ts"] for a in rc.get("articles") or () if a.get("pub_ts") is not None]
            first = min(pubs) if pubs else None
            out.update({"class": "covered", "status_ko": f"보도 추정 (Google 뉴스 {rc.get('count_label') or n}건)",
                        "first_article_utc": iso(first),
                        "first_article_hours": None if first is None else (first - surge_time) / H,
                        "time_ko": None if first is None else first_article_text((first - surge_time) / H)})
        else:
            out.update({"class": "uncovered", "status_ko": "미보도 추정",
                        "time_ko": f"급부상 후 {int(hours)}시간 경과" if window_open else "7일 안에 없음"})
    elif status == "check_failed":
        out.update({"class": "check_failed", "status_ko": "확인 실패", "error": rc.get("error")})
    else:                     # no result yet (run limit, time budget, no recheck)
        out.update({"class": "checking", "status_ko": "확인 중", "waiting": status})
    return out


def prepare_events(en_engine, ko_engine, live_root: str, events: list[dict], now: float) -> dict:
    """EVALUATION ONLY (scripts/gkg_eval.py, gkg_eval_v2.py; not called by build_cards): steps 6-8 for the
    given en new-issue events - event grouping, Korean coverage and class on the GDELT Korean articles
    (gkg_gap.compute_gaps with gkg_match name matching), event articles, disaster share and outlets.
    Returns rows (gkg_gap rows plus ``articles``, ``outlets``, ``disaster``, ``disaster_share``), the
    article indexes and the matches."""
    from trendpulse import gkg_match, gkg_truth
    gap_rules, truth_rules = gkg_gap.load_rules(), gkg_truth.load_rules()
    surge = gkg_gap.surge_times(en_engine.new_events)
    keys = sorted({ev["key"] for ev in events})
    out = {"rows": [], "surge": surge, "keys": keys, "en_idx": {}, "ko_idx": {}, "matches": {}, "event_arts": {},
           "gap_rules": gap_rules, "truth_rules": truth_rules}
    if not keys:
        return out
    first = min(surge[k] for k in keys)
    en_root, ko_root = os.path.join(live_root, "en"), os.path.join(live_root, "ko")
    en_idx = gkg_io.index_slim_articles(en_root, day_str(first), day_str(now), keys)
    # name matching: every key the ko engine has seen -> the event keys
    ko_window = ko_engine.windows.get(("720h", "exact")) or next(iter(ko_engine.windows.values()))
    matches = gkg_match.match_keys(dict.fromkeys(ko_window._v, 1), dict.fromkeys(keys, 1))
    matched = {k: m for k, m in matches.items() if m["en"]}
    ko_idx = gkg_io.index_slim_articles(ko_root, day_str(first - 8 * D), day_str(now), list(matched))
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


KST = timezone(timedelta(hours=9))


def representative_key(keys, surge: dict[str, float]) -> str:
    """The event key that surged first (ties: alphabetical)."""
    return min(keys, key=lambda k: (surge[k], k))


def card_id(rep_key: str, surge_time: float, digits: int = 4) -> str:
    """Stable card number, independent of the other events and of the run: "C-<KST MMDD>-<KST HH>-<hash>",
    hash = first ``digits`` hex of sha1(representative key). Not the evaluation's E0001 numbers."""
    t = datetime.fromtimestamp(surge_time, KST)
    return f"C-{t:%m%d}-{t:%H}-{hashlib.sha1(rep_key.encode('utf-8')).hexdigest()[:digits]}"


def assign_card_ids(rows: list[dict]) -> None:
    """Set row["card_id"]; ids that collide within the build get 8 hex digits (deterministic)."""
    ids = [card_id(r["rep_key"], r["surge_time"]) for r in rows]
    for r, cid in zip(rows, ids):
        r["card_id"] = cid if ids.count(cid) == 1 else card_id(r["rep_key"], r["surge_time"], 8)


def service_events(en_engine, live_root: str, events: list[dict], now: float) -> list[dict]:
    """The card events: the en new-issue events grouped as in rules v1.2 (gkg_gap.group_events) with their
    event articles (24 h after each key's surge) and overseas outlets, numbered with stable card ids
    (card_id; the position-based E numbers of prepare_events change as old events leave the window).
    Uses the en slim files only: no Korean GDELT articles, name matching, coverage classes or disaster share."""
    gap_rules = gkg_gap.load_rules()
    surge_all = gkg_gap.surge_times(en_engine.new_events)
    keys = sorted({ev["key"] for ev in events})
    if not keys:
        return []
    first = min(surge_all[k] for k in keys)
    en_idx = gkg_io.index_slim_articles(os.path.join(live_root, "en"), day_str(first), day_str(now), keys)
    surge = gkg_gap.surge_times(events)
    groups = gkg_gap.group_events(surge, {k: [(a[0], a[1]) for a in v] for k, v in en_idx.items()}, gap_rules)
    rows = []
    for ks in groups:
        s = min(surge[k] for k in ks)
        arts = gkg_gap.event_articles(ks, surge_all, en_idx, gap_rules["url_window_hours"])
        rows.append({"keys": ks, "rep_key": representative_key(ks, surge), "surge_time": s, "surge_time_utc": iso(s), "arts": arts,
                     "articles": len(arts), "outlets": len({a[4] for a in arts if a[4]}),
                     "window_hours": gap_rules["url_window_hours"],
                     # complete once the last key's window [surge(key), + window] has passed
                     "window_end": max(surge_all[k] for k in ks) + gap_rules["url_window_hours"] * H})
    assign_card_ids(rows)
    return rows


STATUS_ORDER = {"uncovered": 0, "checking": 1, "check_failed": 2, "covered": 3}


def build_cards(en_engine, ko_engine, live_root: str, now: float | None = None, *, recheck=None,
                card_days: float = CARD_DAYS, llm=None) -> dict:
    """Cards for recent new-issue events. ``ko_engine`` is not used (kept for the callers: the Korean GKG
    stream is collected for reproducing the evaluation only). ``recheck``: a gkg_recheck.Rechecker or None
    (every card shows 확인 중). ``llm``: a gkg_llm.CardLlm or None (offline summaries)."""
    from trendpulse.gkg_llm import representative_articles
    now = time.time() if now is None else now
    t0 = time.time()
    recent = [ev for ev in en_engine.new_events if ev.get("kind") == "first" and ev["t"] >= now - card_days * D]
    if not recent:
        return {"built_utc": iso(now), "cards": [], "events": 0, "seconds": round(time.time() - t0, 1),
                "note": "no new-issue events in the last %g days" % card_days}
    rows = service_events(en_engine, live_root, recent, now)
    # Google News check of every card event, most overseas outlets first (the run's call and time limits
    # go to the major events; the rest are checked on later runs)
    sources = {r["card_id"]: representative_articles(r["arts"]) for r in rows}
    # the recheck keys its results by the row's "event_id": the card id here (its caches use key + surge only)
    todo = [{k: v for k, v in r.items() if k != "arts"} | {"event_id": r["card_id"], "sources": sources[r["card_id"]]}
            for r in rows]
    todo.sort(key=lambda r: (-(r.get("outlets") or 0), -r["surge_time"], r["card_id"]))
    checks = recheck.run(todo, all_classes=True) if recheck is not None else {}
    cards = []
    for r in rows:
        rc = checks.get(r["card_id"])
        evidence = [{"title": a[5], "domain": a[4], "url": a[1], "utc": iso(a[0])} for a in r["arts"] if a[1]][:3]
        card = {"card_id": r["card_id"], "keys": r["keys"], "names": [key_name(k) for k in r["keys"]],
                "surge_time": r["surge_time"], "surge_utc": r["surge_time_utc"],
                "articles": r["articles"], "outlets": r["outlets"],
                "articles_window_hours": r["window_hours"], "window_24h_complete": now >= r["window_end"],
                "korean": korean_status(rc, r["surge_time"], now), "recheck": rc, "evidence": evidence,
                "sources": sources[r["card_id"]]}
        rcx = rc or {}
        card["basis"] = {"recheck_count": rcx.get("count") if rcx.get("status") == "ok" else None,
                         "recheck_status": rcx.get("status"), "recheck_term_source": rcx.get("term_source"),
                         "recheck_terms": rcx.get("terms") or ([rcx["term"]] if rcx.get("term") else [])}
        card["summary_offline"] = offline_summary(card)
        cards.append(card)
    cards.sort(key=lambda c: (STATUS_ORDER.get(c["korean"]["class"], 9), -c["surge_time"], c["card_id"]))
    for card in cards:                    # display order: the per-run LLM call limit goes to the top cards first
        card["summary_llm"] = llm_summary(card, llm)
        x = card["summary_llm"]
        card["summary"] = "\n".join([x["title"], *x["lines"]]) if x else card["summary_offline"]
    counts = {c: sum(1 for x in cards if x["korean"]["class"] == c) for c in STATUS_ORDER}
    return {"built_utc": iso(now), "cards": cards, "events": len(cards),
            "llm": llm.public() if llm is not None else None,
            "korean_rule": "posthoc_v3 (Google News Korea period search; LLM terms, Wikidata term when none)",
            "summary": counts, "seconds": round(time.time() - t0, 1)}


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
                           "uncovered": sum(c["korean"]["class"] == "uncovered" for c in cards["cards"])}
    return status


def demo_payload(now: float | None = None) -> tuple[dict, dict]:
    """Made-up cards and status for checking the screen (app_gkg.py --demo). Not real data."""
    now = time.time() if now is None else now
    ex = [{"title": f"DEMO 예시 기사 {i}", "domain": "example.com", "url": f"https://example.com/demo/{i}",
           "utc": iso(now - 5 * H + i * 600)} for i in range(1, 4)]

    def card(keys, hours_ago, outlets, articles, recheck):
        st = now - hours_ago * H
        c = {"card_id": card_id(keys[0], st), "keys": keys, "names": [key_name(k) for k in keys], "surge_time": st,
             "surge_utc": iso(st), "articles": articles, "outlets": outlets,
             "articles_window_hours": EVENT_WINDOW_HOURS, "window_24h_complete": hours_ago >= EVENT_WINDOW_HOURS,
             "korean": korean_status(recheck, st, now), "recheck": recheck, "evidence": ex, "summary_llm": None}
        rc = recheck or {}
        c["basis"] = {"recheck_count": rc.get("count") if rc.get("status") == "ok" else None,
                      "recheck_status": rc.get("status"), "recheck_term_source": rc.get("term_source"),
                      "recheck_terms": rc.get("terms") or ([rc["term"]] if rc.get("term") else [])}
        c["summary"] = offline_summary(c)
        return c

    def found(term, hours_ago, first_after_surge_h, n):
        st = now - hours_ago * H
        arts = [{"title": f"DEMO 한국 기사 {i}", "link": f"https://example.com/ko/{i}", "source": "예시일보",
                 "pub_ts": st + first_after_surge_h * H + i * 1800} for i in range(n)]
        return {"status": "ok", "term": term, "terms": [term, term + " 속보"], "term_source": "llm", "count": n,
                "count_label": str(n), "articles": arts, "window_open": hours_ago < 7 * 24, "checked_at": now}

    zero = {"status": "ok", "term": "데모 회사 파업", "terms": ["데모 회사 파업"], "term_source": "llm", "count": 0,
            "count_label": "0", "articles": [], "window_open": True, "checked_at": now}
    cards = [card(["L:demo city, demo country", "O:demo relief agency"], 30, 64, 120,
                  found("데모시 구호 작업", 30, 5.4, 3)),
             card(["P:demo person"], 10, 12, 35, {"status": "check_failed", "term": "데모 인물 사임", "term_source": "llm",
                                                            "error": "HTTP Error 429: Too Many Requests"}),
             card(["O:demo company"], 50, 9, 28, zero),
             card(["P:demo minister"], 70, 0, 0, None),
             card(["L:demo island"], 26, 7, 22, found("데모섬 지진", 26, -3.2, 2)),
             card(["O:demo league"], 190, 55, 80, dict(zero, term="데모 리그 결승", terms=["데모 리그 결승"],
                                                                 window_open=False))]
    cards.sort(key=lambda c: (STATUS_ORDER.get(c["korean"]["class"], 9), -c["surge_time"], c["card_id"]))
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
              "cards": {"events": len(cards), "uncovered": sum(c["korean"]["class"] == "uncovered" for c in cards),
                        "built_utc": iso(now), "seconds": 0.0}, "demo": True}
    return payload, status
