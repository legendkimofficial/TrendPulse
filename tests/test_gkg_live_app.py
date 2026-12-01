import gzip
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import app_gkg  # noqa: E402
from trendpulse import gkg_cards as C  # noqa: E402
from trendpulse.gkg import GkgArticle  # noqa: E402
from trendpulse.gkg_engine import GkgEngine  # noqa: E402

H, D = 3600, 86400
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc).timestamp()


def google(count, surge, first_h=None, term_source="llm", term="알파 사건"):
    """A Google News recheck result as gkg_recheck gives it (first article first_h hours after the surge)."""
    arts = [] if not count else [{"title": f"k{i}", "link": f"https://k.kr/{i}", "source": "k",
                                  "pub_ts": surge + first_h * H + i * 600} for i in range(count)]
    return {"status": "ok", "term": term, "terms": [term], "term_source": term_source, "count": count,
            "count_label": str(count), "articles": arts, "window_open": True, "checked_at": NOW}


def fake_card(eid, state, hours_ago, first_h=2.0):
    """state: covered (first Korean article first_h hours after the surge), uncovered, failed or checking."""
    surge = NOW - hours_ago * H
    rc = {"covered": google(3, surge, first_h), "uncovered": google(0, surge),
          "failed": {"status": "check_failed", "term": "알파 사건", "term_source": "llm"}, "checking": None}[state]
    c = {"card_id": eid, "keys": ["P:alpha"], "names": [C.key_name("P:alpha")], "surge_time": surge,
         "surge_utc": C.iso(surge), "articles": 5, "outlets": 3, "korean": C.korean_status(rc, surge, NOW),
         "recheck": rc, "evidence": [{"title": "<b>t</b>", "domain": "a.com", "url": "https://a.com/1", "utc": C.iso(NOW)}]}
    c["summary"] = C.offline_summary(c)
    return c


class LiveApiTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.cards = os.path.join(self.dir, "cards.json")
        self.status = os.path.join(self.dir, "status.json")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def client(self, demo=False):
        return app_gkg.create_live_app(self.cards, self.status, demo=demo).test_client()

    def write(self):
        cards = [fake_card("E0001", "uncovered", 30), fake_card("E0002", "covered", 50, 2.0),
                 fake_card("E0003", "uncovered", 200)]
        C.write_json_atomic(self.cards, {"built_utc": C.iso(NOW), "cards": cards, "events": 3, "seconds": 1.0})
        C.write_json_atomic(self.status, {"updated_utc": C.iso(NOW), "next_expected_utc": C.iso(NOW + 900),
                                          "streams": {}, "held_by_5pct_rule": []})

    def test_waiting_without_files(self):
        c = self.client()
        self.assertEqual(c.get("/api/live/status").get_json()["status"], "waiting")
        d = c.get("/api/live/cards").get_json()
        self.assertEqual((d["status"], d["cards"]), ("waiting", []))

    def test_cards_filter_and_status(self):
        self.write()
        c = self.client()
        s = c.get("/api/live/status").get_json()
        self.assertEqual((s["status"], s["demo"], s["next_expected_utc"]), ("ok", False, "2026-12-20T12:15:00Z"))
        d = c.get("/api/live/cards?major=0").get_json()          # step 12: the default is major events only
        self.assertEqual((d["filter"], d["total"], d["uncovered"]), ("uncovered", 3, 2))
        self.assertEqual([x["card_id"] for x in d["cards"]], ["E0001", "E0003"])
        k0, k1 = d["cards"][0]["korean"], d["cards"][1]["korean"]
        self.assertEqual((k0["status_ko"], k0["time_ko"]), ("미보도 추정", "급부상 후 30시간 경과"))
        self.assertEqual((k1["status_ko"], k1["time_ko"]), ("미보도 추정", "7일 안에 없음"))     # window closed
        self.assertEqual(len(c.get("/api/live/cards?filter=all").get_json()["cards"]), 3)
        self.assertEqual(c.get("/api/live/cards?filter=x").status_code, 400)

    def test_major_toggle_hides_small_events_and_sorts_by_outlets(self):
        cards = [fake_card("E0001", "uncovered", 30), fake_card("E0002", "uncovered", 20),
                 fake_card("E0003", "uncovered", 10), fake_card("E0004", "covered", 5, 1.0)]
        for c, n in zip(cards, (60, 49, 120, 300)):
            c["outlets"] = n
        C.write_json_atomic(self.cards, {"built_utc": C.iso(NOW), "cards": cards, "events": 4, "seconds": 1.0})
        c = self.client()
        d = c.get("/api/live/cards").get_json()                   # default: major only, N from the post-hoc rules
        self.assertEqual((d["major"], d["major_n"], d["hidden"]), (True, 50, 1))
        self.assertEqual([x["card_id"] for x in d["cards"]], ["E0003", "E0001"])   # most outlets first
        d = c.get("/api/live/cards?major=0").get_json()
        self.assertEqual((d["major"], d["hidden"]), (False, 0))
        self.assertEqual([x["card_id"] for x in d["cards"]], ["E0003", "E0001", "E0002"])
        d = c.get("/api/live/cards?filter=all").get_json()        # the 전체 사건 tab is not filtered
        self.assertEqual((d["major"], len(d["cards"])), (False, 4))
        html = c.get("/").get_data(as_text=True)
        self.assertIn('id="majorOnly" checked', html)
        self.assertIn("주요 사건만", html)

    def test_page_and_demo_banner(self):
        self.write()
        html = self.client().get("/").get_data(as_text=True)
        self.assertIn("한국 미보도", html)
        self.assertIn("gkg_live.js", html)
        self.assertNotIn("DEMO 데이터", html)
        c = self.client(demo=True)
        html = c.get("/").get_data(as_text=True)
        self.assertIn('class="live-demo-banner"', html)
        self.assertIn("DEMO 데이터", html)
        d = c.get("/api/live/cards?filter=all").get_json()
        self.assertTrue(d["demo"])
        self.assertEqual(d["total"], 6)
        self.assertEqual({x["korean"]["class"] for x in d["cards"]}, {"covered", "uncovered", "check_failed", "checking"})
        self.assertTrue(all(x["korean"]["estimated"] and "basis" in x for x in d["cards"]))
        for x in d["cards"]:                                  # service trim: no disaster, v1, v2 or CLASS_KO fields
            self.assertFalse({"disaster", "disaster_share", "korean_v1", "korean_v2"} & set(x))
            self.assertFalse({"v1_name_match", "v2_class", "v2_status_ko"} & set(x["basis"]))
        # demo cards by their first key (card ids are C-<KST date>-<hour>-<hash>, not E numbers)
        lbl = {"L:demo city, demo country": "E0001", "P:demo person": "E0002", "O:demo company": "E0003",
               "P:demo minister": "E0004", "L:demo island": "E0005", "O:demo league": "E0006"}
        self.assertTrue(all(x["card_id"].startswith("C-") and "event_id" not in x for x in d["cards"]))
        by = {lbl[x["keys"][0]]: x["korean"] for x in d["cards"]}
        self.assertEqual((by["E0001"]["status_ko"], by["E0001"]["time_ko"]),
                         ("보도 추정 (Google 뉴스 3건)", "급부상 후 5시간 뒤 첫 한국 기사"))
        self.assertEqual(by["E0005"]["time_ko"], "급부상 전부터 관련 기사 있음")      # no number before the surge
        self.assertEqual((by["E0003"]["status_ko"], by["E0003"]["time_ko"]), ("미보도 추정", "급부상 후 50시간 경과"))
        self.assertEqual((by["E0006"]["status_ko"], by["E0006"]["time_ko"]), ("미보도 추정", "7일 안에 없음"))
        self.assertEqual(by["E0002"]["status_ko"], "확인 실패")
        self.assertEqual(by["E0004"]["status_ko"], "확인 중")
        cards = {lbl[x["keys"][0]]: x for x in d["cards"]}
        self.assertEqual((cards["E0002"]["window_24h_complete"], cards["E0001"]["window_24h_complete"]), (False, True))
        self.assertEqual(cards["E0004"]["articles"], 0)
        self.assertIn("급부상 후 해외 기사 없음", cards["E0004"]["summary"])
        self.assertIn("재현율 89%, 특이도 73%", html)
        self.assertIn("n=29", html)
        self.assertTrue(c.get("/api/live/status").get_json()["demo"])
        r = self.client().get("/static/gkg_live.js")
        self.assertEqual(r.status_code, 200)
        r.close()

    def test_screen_fixes_2026_12_01(self):
        self.write()
        c = self.client()
        html = c.get("/").get_data(as_text=True)
        self.assertIn("/static/style.css", html)
        r = c.get("/static/style.css")                                     # [hidden] beats .live-cards display:grid
        self.assertIn("[hidden] { display: none !important; }", r.get_data(as_text=True))
        r.close()
        r = c.get("/static/gkg_live.js")
        js = r.get_data(as_text=True)
        r.close()
        self.assertIn('getElementById("cards").hidden = !!tab', js)
        self.assertIn('getElementById("accuracyNote").hidden = !!tab', js)
        # 판정 근거 starts with the Google News recheck count and the LLM search terms
        self.assertIn('"Google 뉴스 재확인 " + (rc.count_label', js)
        self.assertIn('"LLM 검색어 "', js)
        self.assertIn("live-basis-top", js)
        # service trim (2026-12-01): no v1 name line, no v2 line, no disaster badge, no CLASS_KO classes
        for gone in ("v1 이름 일치", "v1_name_match", "v2 장소·테마", "disaster", "재난", "korea_first", "6h-7d", "0-6h"):
            self.assertNotIn(gone, js)
        self.assertIn("k.time_ko", js)
        for part in ("급부상 후 해외 기사 없음", " (집계 중)", "시간 기준)", "overseasText(c)"):
            self.assertIn(part, js)
        # screen review (2026-12-01): one 판정 근거 row (no separate 재확인 row), terms-2 note, ko marked eval-only
        self.assertNotIn('text: "재확인"', js)
        self.assertNotIn("recheckText", js)
        self.assertIn("한 번에 50건 제한, 다음 실행에서 확인", js)
        self.assertIn("(평가용, 카드 판정에 쓰지 않음)", js)
        self.assertIn("재현율 89%, 특이도 73%입니다(검색어 규칙 terms-2로 측정, 현재 화면의 terms-3은 미측정)", html)

    def test_v04_design(self):
        """Same head, icon sprite and appbar as main v0.4 (index.html); new CSS only .live- with style.css colors."""
        import re
        self.write()
        c = self.client()
        html = c.get("/").get_data(as_text=True)
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web")
        with open(os.path.join(root, "templates", "index.html"), encoding="utf-8") as f:
            index = f.read()
        for part in ("pretendardvariable-dynamic-subset.min.css", "@fontsource-variable/jetbrains-mono", "/static/style.css",
                     'class="appbar"', 'class="brand-name">Trend Pulse <span class="ver">v0.5-live</span>',
                     "GDELT 실시간 · 해외 급부상 사건과 한국 보도", 'class="th-system"', 'class="th-light"', 'class="th-dark"',
                     'localStorage.getItem("tp-theme")', "/static/gkg_live.css"):
            self.assertIn(part, html)
        sprite = re.findall(r'<symbol id="[^"]+"[^>]*>.*?</symbol>', index)
        self.assertGreater(len(sprite), 20)
        for sym in sprite:
            self.assertIn(sym, html)
        icon = re.search(r'<link rel="icon"[^>]+>', index).group(0)
        self.assertIn(icon, html)
        self.assertNotIn("<style", html)                                     # no page-level colors
        with open(os.path.join(root, "static", "gkg_live.css"), encoding="utf-8") as f:
            css = re.sub(r"/\*.*?\*/", "", f.read(), flags=re.S)
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", css))
        for sel in re.findall(r"([^{}@]+)\{", css):
            for one in sel.split(","):
                one = one.strip()
                if one and not one.startswith(("from", "to", "media")):
                    self.assertIn(".live-", one, one)
        r = c.get("/static/gkg_live.js")
        js = r.get_data(as_text=True)
        r.close()
        self.assertIn('"tp-theme"', js)
        self.assertNotIn("var(--none", js)

    def test_cli_modes(self):
        self.assertEqual(app_gkg.parse_args([])[1], "live")
        self.assertEqual(app_gkg.parse_args(["--live"])[1], "live")
        self.assertEqual(app_gkg.parse_args(["--demo"])[1], "demo")
        self.assertEqual(app_gkg.parse_args(["--live", "--demo"])[1], "demo")
        a, mode = app_gkg.parse_args(["--archive-2024"])
        # the 2024 range is written out: CacheConfig(start=None) would not match the built cache's fingerprint
        self.assertEqual((mode, a.start, a.end), ("archive", "2024-09-15", "2024-11-14"))
        self.assertEqual(app_gkg.parse_args(["--archive-2024", "--start", "2024-10-01"])[0].start, "2024-10-01")
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            app_gkg.parse_args(["--archive-2024", "--demo"])

    def test_2024_app_still_builds(self):
        self.assertTrue(callable(app_gkg.create_app))
        self.assertEqual(app_gkg.TABS, ("major", "new", "trend"))


class CardTextTest(unittest.TestCase):
    S = NOW - 30 * H

    def k(self, rc, surge=None):
        return C.korean_status(rc, self.S if surge is None else surge, NOW)

    def test_covered_time_from_first_google_article(self):
        k = self.k(google(3, self.S, 5.6))
        self.assertEqual((k["class"], k["status_ko"]), ("covered", "보도 추정 (Google 뉴스 3건)"))
        self.assertEqual((k["time_ko"], round(k["first_article_hours"], 1)), ("급부상 후 5시간 뒤 첫 한국 기사", 5.6))
        self.assertEqual(k["first_article_utc"], C.iso(self.S + 5.6 * H))
        self.assertEqual(self.k(google(1, self.S, 0.4))["time_ko"], "급부상 후 1시간 안에 첫 한국 기사")
        # the search starts 1 day before the surge: a first article before it gets no number (no delay shown);
        # the judgment (count >= 1 in surge - 1 day .. surge + 7 days) is unchanged
        for h in (-7.2, -0.5, -23.9):
            k = self.k(google(2, self.S, h))
            self.assertEqual((k["class"], k["time_ko"]), ("covered", "급부상 전부터 관련 기사 있음"))
        self.assertLess(self.k(google(2, self.S, -7.2))["first_article_hours"], 0)

    def test_uncovered_failed_checking(self):
        k = self.k(google(0, self.S))
        self.assertEqual((k["class"], k["status_ko"], k["time_ko"]), ("uncovered", "미보도 추정", "급부상 후 30시간 경과"))
        closed = self.k(google(0, NOW - 8 * D), surge=NOW - 8 * D)
        self.assertEqual((closed["time_ko"], closed["window_open"]), ("7일 안에 없음", False))
        f = self.k({"status": "check_failed", "error": "HTTP Error 429", "term_source": "llm"})
        self.assertEqual((f["class"], f["status_ko"], f["time_ko"]), ("check_failed", "확인 실패", None))
        for rc in (None, {"key": "P:a", "status": "not_checked_limit"}, {"key": "P:a", "status": "not_checked_time"}):
            c = self.k(rc)
            self.assertEqual((c["class"], c["status_ko"], c["time_ko"]), ("checking", "확인 중", None))

    def test_wikidata_term_result_is_used_and_labelled(self):
        k = self.k(google(2, self.S, 3.0, term_source="wikidata_ko", term="알파"))
        self.assertEqual((k["class"], k["term_source"]), ("covered", "wikidata_ko"))
        self.assertEqual(self.k(google(0, self.S, term_source="wikidata_ko"))["class"], "uncovered")

    def test_english_name_searches_are_not_judged(self):
        for src in ("no_ko_label", "no_entity", "lookup_failed"):
            for rc in (google(5, self.S, 2.0, term_source=src, term="alpha"), google(0, self.S, term_source=src),
                       {"status": "check_failed", "term": "alpha", "term_source": src}):
                k = self.k(rc)
                self.assertEqual((k["class"], k["status_ko"], k["time_ko"], k["waiting"]),
                                 ("checking", "확인 중", None, "english_name_search"), (src, rc["status"]))

    def test_overseas_counts_text(self):
        c = fake_card("E1", "uncovered", 30)
        self.assertEqual(C.overseas_text(c), "해외 3개 매체 5건(급부상 후 24시간 기준)")
        c.update(window_24h_complete=False, articles_window_hours=24)
        self.assertEqual(C.overseas_text(c), "해외 3개 매체 5건(급부상 후 24시간 기준) (집계 중)")
        c.update(articles=0, outlets=0, window_24h_complete=True)
        self.assertEqual(C.overseas_text(c), "급부상 후 해외 기사 없음")
        self.assertIn("alpha: 급부상 후 해외 기사 없음.", C.offline_summary(c))

    def test_offline_summary_and_llm_slot(self):
        c = fake_card("E1", "uncovered", 3)
        self.assertIn("alpha: 해외 3개 매체 5건", c["summary"])
        self.assertIn("한국 미보도 추정, 급부상 후 3시간 경과", c["summary"])
        self.assertNotIn("재난", c["summary"])
        self.assertIn("한국 보도 추정 (Google 뉴스 3건), 급부상 후 2시간 뒤 첫 한국 기사", fake_card("E2", "covered", 9)["summary"])
        self.assertIsNone(C.llm_summary(c))


def write_slim(root, day, hhmm, recs):
    d = os.path.join(root, "slim", day)
    os.makedirs(d, exist_ok=True)
    with gzip.open(os.path.join(d, hhmm + ".jsonl.gz"), "wt", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r) + "\n")


def rec(ts, url, persons=(), places=(), themes=(), domain="a.com", title="t"):
    return {"id": url, "ts": datetime.fromtimestamp(ts, timezone.utc).strftime("%Y%m%d%H%M%S"), "domain": domain,
            "url": url, "title": title, "persons": list(persons), "orgs": [], "places": list(places),
            "themes": list(themes), "tone": None}


class BuildCardsTest(unittest.TestCase):
    def test_end_to_end_on_synthetic_streams(self):
        root = tempfile.mkdtemp()
        try:
            S = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc).timestamp()
            en, ko = os.path.join(root, "en"), os.path.join(root, "ko")
            day = "2026-12-18"
            q = ["NATURAL_DISASTER_EARTHQUAKE"]
            write_slim(en, day, "1200", [rec(S, f"https://e{i}.com/q", ["Storm Alpha"], themes=q if i < 3 else [],
                                             domain=f"e{i}.com", title=f"Quake {i}") for i in range(5)])
            # ko: data every slot from 10 days before; one Korean article 2 h after the surge
            for k in range(10 * 96 + 60):
                t = S - 10 * D + k * 900
                dt = datetime.fromtimestamp(t, timezone.utc)
                recs = [rec(t, "https://k.kr/1", ["Storm-Alpha"], domain="k.kr")] if t == S + 2 * H else []
                write_slim(ko, dt.strftime("%Y-%m-%d"), dt.strftime("%H%M"), recs)

            class FakeEngine:
                def __init__(self, keys, events=()):
                    w = type("W", (), {})()
                    w._v = dict.fromkeys(keys, 1.0)
                    self.windows = {("720h", "exact"): w}
                    self.new_events = list(events)
            en_eng = FakeEngine(["P:storm alpha"], [{"t": S, "key": "P:storm alpha", "kind": "first"},
                                                     {"t": S - 30 * D, "key": "P:old", "kind": "first"}])
            ko_eng = FakeEngine(["P:storm-alpha"])
            # the service path calls none of the evaluation steps (v1 names, v2, disaster, GDELT-Korean classes)
            from unittest import mock
            from trendpulse import gkg_gap, gkg_gap_v2, gkg_match, gkg_truth

            def boom(*a, **k):
                raise AssertionError("evaluation module called from the service path")
            patches = [mock.patch.object(gkg_match, "match_keys", boom), mock.patch.object(gkg_truth, "load_rules", boom),
                       mock.patch.object(gkg_truth, "disaster_share", boom), mock.patch.object(gkg_gap, "compute_gaps", boom),
                       mock.patch.object(gkg_gap_v2, "load_rules", boom), mock.patch.object(gkg_gap_v2, "event_coverage", boom)]
            for p in patches:
                p.start()
            try:
                bare = C.build_cards(en_eng, None, root, NOW)                # no recheck: 확인 중; no ko state needed
                calls = []

                class FakeRecheck:
                    def run(self, rows, all_classes=False):
                        calls.append((all_classes, [r["event_id"] for r in rows], rows[0]["sources"][0]["title"]))
                        return {rows[0]["event_id"]: google(2, S, 1.5)}
                out = C.build_cards(en_eng, ko_eng, root, NOW, recheck=FakeRecheck())
            finally:
                for p in patches:
                    p.stop()
            self.assertEqual(bare["korean_rule"].split(" ")[0], "posthoc_v3")
            self.assertEqual(bare["cards"][0]["korean"]["status_ko"], "확인 중")
            self.assertEqual(out["events"], 1)                       # the 30-day-old event gets no card
            card = out["cards"][0]
            self.assertEqual((card["card_id"], card["keys"], card["articles"], card["outlets"]),
                             ("C-1218-21-7f84", ["P:storm alpha"], 5, 5))           # 12-18 12:00 UTC = 21:00 KST
            self.assertEqual(len(card["evidence"]), 3)
            self.assertEqual(calls, [(True, ["C-1218-21-7f84"], "Quake 0")])
            self.assertEqual((card["korean"]["class"], card["korean"]["time_ko"]), ("covered", "급부상 후 1시간 뒤 첫 한국 기사"))
            self.assertFalse({"disaster", "disaster_share", "korean_v1", "korean_v2"} & set(card))
            self.assertEqual(card["basis"], {"recheck_count": 2, "recheck_status": "ok", "recheck_term_source": "llm",
                                             "recheck_terms": ["알파 사건"]})
            self.assertEqual(out["summary"], {"uncovered": 0, "checking": 0, "check_failed": 0, "covered": 1})
            self.assertEqual((card["articles_window_hours"], card["window_24h_complete"]), (24.0, True))
            early = C.build_cards(en_eng, None, root, S + 5 * H)["cards"][0]       # 5 h after the surge
            self.assertFalse(early["window_24h_complete"])
            self.assertIn("(집계 중)", early["summary"])
            # evaluation scripts still get the GDELT-Korean class and disaster share from prepare_events
            prep = C.prepare_events(en_eng, ko_eng, root, [e for e in en_eng.new_events if e["t"] >= S], NOW)
            r = prep["rows"][0]
            self.assertEqual((r["event_id"], r["class"], r["gap_hours"], r["disaster"]), ("E0001", "0-6h", 2.0, True))
        finally:
            shutil.rmtree(root)

    def test_no_events_gives_empty_cards(self):
        class E:
            new_events = []
            windows = {}
        out = C.build_cards(E(), E(), tempfile.gettempdir(), NOW)
        self.assertEqual((out["cards"], out["events"]), ([], 0))


class CardIdTest(unittest.TestCase):
    def test_format_and_representative_key(self):
        import hashlib
        s = datetime(2026, 12, 1, 8, 30, tzinfo=timezone.utc).timestamp()             # 17:30 KST
        self.assertEqual(C.card_id("P:alpha", s), "C-1201-17-" + hashlib.sha1(b"P:alpha").hexdigest()[:4])
        self.assertRegex(C.card_id("P:alpha", s), r"^C-\d{4}-\d{2}-[0-9a-f]{4}$")
        surge = {"P:b": s, "P:a": s, "O:c": s - H}
        self.assertEqual(C.representative_key(["P:b", "P:a", "O:c"], surge), "O:c")   # earliest surge
        self.assertEqual(C.representative_key(["P:b", "P:a"], surge), "P:a")          # tie: alphabetical

    def test_collisions_get_8_digits(self):
        s = NOW
        rows = [{"rep_key": "P:a", "surge_time": s}, {"rep_key": "P:b", "surge_time": s}]
        from unittest import mock
        with mock.patch.object(C, "card_id", lambda k, t, digits=4: f"C-x-{digits}-{k}" if digits == 8 else "C-same"):
            C.assign_card_ids(rows)
        self.assertEqual([r["card_id"] for r in rows], ["C-x-8-P:a", "C-x-8-P:b"])

    def test_ids_do_not_change_when_older_events_leave_the_window(self):
        root = tempfile.mkdtemp()
        try:
            S1 = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc).timestamp()
            S2 = S1 + 5 * D
            for st, who in ((S1, "Old One"), (S2, "New Two")):
                dt = datetime.fromtimestamp(st, timezone.utc)
                write_slim(os.path.join(root, "en"), dt.strftime("%Y-%m-%d"), dt.strftime("%H%M"),
                           [rec(st, f"https://e{i}.com/{who}", [who], domain=f"e{i}.com") for i in range(3)])

            class Eng:
                new_events = [{"t": S1, "key": "P:old one", "kind": "first"}, {"t": S2, "key": "P:new two", "kind": "first"}]
            both = C.build_cards(Eng(), None, root, S2 + 2 * D)                          # both within 8 days
            later = C.build_cards(Eng(), None, root, S1 + 8 * D + H)                       # the old one has left
            ids_both = {c["keys"][0]: c["card_id"] for c in both["cards"]}
            ids_later = {c["keys"][0]: c["card_id"] for c in later["cards"]}
            self.assertEqual(set(ids_both), {"P:old one", "P:new two"})
            self.assertEqual(ids_later, {"P:new two": ids_both["P:new two"]})
        finally:
            shutil.rmtree(root)


class StatusTest(unittest.TestCase):
    def test_status_counts_and_5pct_rule(self):
        eng = GkgEngine()
        t0 = int(NOW - 10 * D) // 900 * 900
        n = 0
        for s in range(10 * 96):
            if s % 10 == 0:                                         # 10% of the slots have no article
                continue
            eng.process(GkgArticle(idx=n, ts=t0 + s * 900, domain="a.com", url=f"u{n}", title="", keys=("P:a",),
                                   countries=(), tone=None))
            n += 1
        last = datetime.fromtimestamp(t0 + (10 * 96 - 1) * 900, timezone.utc).strftime("%Y%m%d%H%M%S")
        st = C.build_status({"en": eng}, {"en": {"last_slot": last, "slots_fed": 960, "slots_missing": 0}}, now=NOW)
        cov = st["streams"]["en"]["coverage"]
        self.assertEqual((cov["expected"], cov["missing"]), (959, 95))
        self.assertEqual((st["streams"]["en"]["missing_ratio_404"], st["streams"]["en"]["empty_slots"]), (0.0, 95))
        # the ko engine's gaps are reported but never put in held_by_5pct_rule (its judgments are not used)
        st2 = C.build_status({"ko": eng}, {"ko": {"last_slot": last, "slots_fed": 960, "slots_missing": 3}}, now=NOW)
        self.assertEqual(st2["held_by_5pct_rule"], [])
        self.assertEqual((st2["streams"]["ko"]["slots_missing_404"], st2["streams"]["ko"]["empty_slots"]), (3, 92))
        self.assertTrue({"stream": "en", "window": "72h"}.items() <= st["held_by_5pct_rule"][0].items())
        self.assertEqual(st["next_expected_utc"], "2026-12-20T12:15:00Z")
        self.assertEqual(st["streams"]["en"]["articles_total"], n)


if __name__ == "__main__":
    unittest.main()
