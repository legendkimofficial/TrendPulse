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


def fake_card(eid, cls, hours_ago, gap=None, ko_keys=("P:x",)):
    r = {"surge_time": NOW - hours_ago * H, "class": cls, "gap_hours": gap, "first_covered_utc": None,
         "ko_keys": list(ko_keys), "baseline_b": 0.0, "threshold": 1, "bin_counts": [0] * 8}
    c = {"event_id": eid, "keys": ["P:alpha"], "names": [C.key_name("P:alpha")], "surge_time": r["surge_time"],
         "surge_utc": C.iso(r["surge_time"]), "disaster": False, "disaster_share": 0.0, "articles": 5, "outlets": 3,
         "korean": C.korean_status(r, NOW), "recheck": None,
         "evidence": [{"title": "<b>t</b>", "domain": "a.com", "url": "https://a.com/1", "utc": C.iso(NOW)}]}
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
        cards = [fake_card("E0001", "none_within_7d", 30), fake_card("E0002", "0-6h", 50, 2.0),
                 fake_card("E0003", "none_within_7d", 200, ko_keys=())]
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
        self.assertEqual([x["event_id"] for x in d["cards"]], ["E0001", "E0003"])
        self.assertEqual(d["cards"][0]["korean"]["status_ko"], "미보도 30시간째")
        self.assertEqual(d["cards"][1]["korean"]["status_ko"], "7일 안에 없음")         # window closed
        self.assertTrue(d["cards"][1]["korean"]["name_unmatched"])
        self.assertEqual(len(c.get("/api/live/cards?filter=all").get_json()["cards"]), 3)
        self.assertEqual(c.get("/api/live/cards?filter=x").status_code, 400)

    def test_major_toggle_hides_small_events_and_sorts_by_outlets(self):
        cards = [fake_card("E0001", "none_within_7d", 30), fake_card("E0002", "none_within_7d", 20),
                 fake_card("E0003", "none_within_7d", 10), fake_card("E0004", "0-6h", 5, 1.0)]
        for c, n in zip(cards, (60, 49, 120, 300)):
            c["outlets"] = n
        C.write_json_atomic(self.cards, {"built_utc": C.iso(NOW), "cards": cards, "events": 4, "seconds": 1.0})
        c = self.client()
        d = c.get("/api/live/cards").get_json()                   # default: major only, N from the post-hoc rules
        self.assertEqual((d["major"], d["major_n"], d["hidden"]), (True, 50, 1))
        self.assertEqual([x["event_id"] for x in d["cards"]], ["E0003", "E0001"])   # most outlets first
        d = c.get("/api/live/cards?major=0").get_json()
        self.assertEqual((d["major"], d["hidden"]), (False, 0))
        self.assertEqual([x["event_id"] for x in d["cards"]], ["E0003", "E0001", "E0002"])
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
        self.assertEqual(d["total"], 5)
        self.assertEqual({x["korean"]["class"] for x in d["cards"]}, {"covered", "none_within_7d", "0-6h", "korea_first"})
        self.assertTrue(all(x["korean"]["estimated"] and "basis" in x for x in d["cards"]))
        by = {x["event_id"]: x["korean"] for x in d["cards"]}
        self.assertEqual((by["E0001"]["status_ko"], by["E0001"]["rule"]), ("보도 추정 (Google 뉴스 3건)", "posthoc_v3"))
        self.assertEqual(by["E0003"]["status_ko"], "미보도 추정")                     # v3 overrides v2 6h-7d
        self.assertTrue(by["E0002"]["v3_pending"])                                    # search failed: v2 kept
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
        self.assertLess(js.index("basis-top"), js.index("basisText(c.basis)"))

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
    def test_korean_status(self):
        base = {"surge_time": NOW - 5 * H, "gap_hours": None, "first_covered_utc": None, "ko_keys": [],
                "baseline_b": 0, "threshold": 1, "bin_counts": []}
        self.assertEqual(C.korean_status({**base, "class": "none_within_7d"}, NOW)["status_ko"], "미보도 5시간째")
        s = C.korean_status({**base, "class": "6h-7d", "gap_hours": 20.25, "ko_keys": ["P:a"]}, NOW)
        self.assertEqual((s["status_ko"], s["name_unmatched"]), ("6시간~7일 (+20.2시간)", False))
        self.assertEqual(C.korean_status({**base, "class": "korea_first", "gap_hours": -3}, NOW)["status_ko"],
                         "한국 먼저 (-3.0시간)")

    def test_v2_status_labels(self):
        row = {"surge_time": NOW - 9.5 * H, "ko_keys": [], "class": "none_within_7d"}
        v2 = {"class": "none_within_7d", "gap_hours": None, "first_covered_time": None, "baseline_b": 0.0,
              "threshold": 1, "bin_counts": [0] * 8}
        k = C.korean_status_v2(v2, row, NOW)
        self.assertEqual((k["status_ko"], k["estimated"], k["name_unmatched"]), ("미보도 추정 9시간째", True, True))
        old = {**row, "surge_time": NOW - 8 * D}
        self.assertEqual(C.korean_status_v2(v2, old, NOW)["status_ko"], "7일 안에 없음 (추정)")
        cov = {**v2, "class": "0-6h", "gap_hours": 2.0, "first_covered_time": NOW - 7.5 * H}
        k = C.korean_status_v2(cov, row, NOW)
        self.assertEqual(k["status_ko"], "보도 추정 · 6시간 안 (+2.0시간)")
        self.assertEqual(k["first_covered_utc"], C.iso(NOW - 7.5 * H))
        c = fake_card("E9", "none_within_7d", 3)
        c["korean"] = C.korean_status_v2(v2, {**row, "surge_time": NOW - 3 * H}, NOW)
        self.assertIn("한국 미보도 추정 3시간째", C.offline_summary(c))

    def test_offline_summary_and_llm_slot(self):
        c = fake_card("E1", "none_within_7d", 3)
        self.assertIn("alpha: 해외 3개 매체 5건", c["summary"])
        self.assertIn("미보도 3시간째", c["summary"])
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
            # without the idf corpus (2026-10-31 .. 11-29 is not in this folder) v2 fails and v1 is shown
            bare = C.build_cards(en_eng, ko_eng, root, NOW)
            self.assertEqual((bare["korean_rule"], bare["fallback_rule"]), ("posthoc_v3 (LLM terms + Google News)", "v1 names"))
            self.assertIn("idf corpus", bare["v2_error"])
            with open(os.path.join(root, "theme_df_2026-10-31_2026-11-29.json"), "w", encoding="utf-8") as f:
                json.dump({"range": ["2026-10-31", "2026-11-29"], "articles": 1000,
                           "df": {"NATURAL_DISASTER_EARTHQUAKE": 10}}, f)
            out = C.build_cards(en_eng, ko_eng, root, NOW)
            self.assertEqual(out["events"], 1)                       # the 30-day-old event gets no card
            card = out["cards"][0]
            self.assertEqual((card["keys"], card["articles"], card["outlets"]), (["P:storm alpha"], 5, 5))
            self.assertEqual((card["disaster"], round(card["disaster_share"], 2)), (True, 0.6))
            self.assertEqual(card["korean"]["class"], "0-6h")
            self.assertEqual(card["korean"]["ko_keys"], ["P:storm-alpha"])
            self.assertEqual(card["korean"]["gap_hours"], 2.0)
            self.assertEqual(len(card["evidence"]), 3)
            self.assertIsNone(card["recheck"])
            # step 13 follow-up: the card shows the post-hoc v2 estimate; v1 and the basis are kept
            self.assertEqual(out["fallback_rule"], "posthoc_v2 (estimate)")
            self.assertIsNone(out["v2_error"])
            self.assertTrue(card["korean"]["estimated"])
            self.assertEqual(card["korean"]["class"], "0-6h")               # no places: v1 name matches only
            self.assertTrue(card["korean"]["status_ko"].startswith("보도 추정"))
            self.assertTrue(card["korean"]["v3_pending"])                   # no recheck: v2 shown, marked
            self.assertTrue(card["korean"]["status_ko"].endswith("Google 뉴스 확인 전"))
            self.assertEqual(card["korean_v2"]["class"], "0-6h")
            self.assertEqual(card["korean_v1"]["class"], "0-6h")
            b = card["basis"]
            self.assertEqual((b["v1_name_match"], b["v2_place_theme_articles"], b["v2_name_articles"],
                              b["recheck_count"]), (True, 0, 1, None))
            self.assertTrue(os.path.exists(os.path.join(root, "theme_df_2026-10-31_2026-11-29.json")))
            v1only = C.build_cards(en_eng, ko_eng, root, NOW, use_v2=False)
            self.assertEqual(v1only["fallback_rule"], "v1 names")
            self.assertNotIn("estimated", v1only["cards"][0]["korean"])
        finally:
            shutil.rmtree(root)

    def test_no_events_gives_empty_cards(self):
        class E:
            new_events = []
            windows = {}
        out = C.build_cards(E(), E(), tempfile.gettempdir(), NOW)
        self.assertEqual((out["cards"], out["events"]), ([], 0))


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
