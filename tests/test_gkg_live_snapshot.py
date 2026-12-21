"""Live 신규 이슈 / 반짝·꾸준 tabs, key detail and questions from snapshot.json (step 10 supplement)."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import app_gkg  # noqa: E402
from tests.test_gkg_live_app import rec, write_slim  # noqa: E402
from trendpulse import gkg_cards as C  # noqa: E402
from trendpulse import gkg_live_snapshot as LS  # noqa: E402
from trendpulse.gkg_engine import GkgEngine, GkgEngineConfig  # noqa: E402
from trendpulse.gkg_live import SlotReader, save_state  # noqa: E402

H, D = 3600, 86400
START = datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc).timestamp()
SLOTS = 2 * 96                       # two days of 15-minute slots, every slot has articles
BURST_FROM = SLOTS - 24              # the burst key appears in the last 6 hours only
NO_KEYS = {"LLM_API_KEY": "", "LLM_BASE_URL": "", "LLM_MODEL": "", "UPSTAGE_API_KEY": ""}
FAST = GkgEngineConfig(new_warmup_days=0.5, trend_warmup_days=1.0, new_min_articles=2, new_min_outlets=2,
                       top_m=50, evidence_top=10)


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def slot_records(k):
    t = START + k * 900
    recs = [rec(t, f"https://a.com/s{k}", ["Steady Sam"], domain="a.com", title=f"steady {k}"),
            rec(t, f"https://a.com/s{k}", ["Steady Sam"], domain="a.com", title="duplicate url")]
    if k >= BURST_FROM:
        recs += [rec(t, f"https://b{i}.com/{k}", ["Burst Bob", "Steady Sam"], domain=f"b{i}.com",
                     title=f"burst {k} {i}") for i in range(3)]
    return t, recs


def write_stream(root, upto=SLOTS):
    for k in range(upto):
        t, recs = slot_records(k)
        dt = datetime.fromtimestamp(t, timezone.utc)
        write_slim(root, dt.strftime("%Y-%m-%d"), dt.strftime("%H%M"), recs)


def feed(eng, reader, root, ks):
    for k in ks:
        dt = datetime.fromtimestamp(START + k * 900, timezone.utc)
        for a in reader.read(os.path.join(root, "slim", dt.strftime("%Y-%m-%d"), dt.strftime("%H%M") + ".jsonl.gz")):
            eng.process(a)


class ReadinessTest(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(LS.readiness("warming_up", 3.5, 7.0)["label_ko"], "준비 중 (4일 남음)")
        self.assertEqual(LS.readiness("warming_up", 3.5, 21.0)["label_ko"], "준비 중 (18일 남음)")
        self.assertEqual(LS.readiness("warming_up", 6.99, 7.0)["label_ko"], "준비 중 (1일 남음)")
        r = LS.readiness("ok", 9.0, 7.0)
        self.assertEqual((r["label_ko"], r["days_left"]), ("", 0.0))
        self.assertTrue(LS.readiness("insufficient", 9.0, 7.0)["label_ko"].startswith("근거 부족"))
        self.assertTrue(LS.readiness("waiting", None, 7.0)["label_ko"].startswith("준비 중"))

    def test_history_trim_and_replace(self):
        h = LS.update_history(None, 100 * H, {"P:a": (1.0, 2.0, 3.0)}, ["P:a"])
        h = LS.update_history(h, 101 * H, {"P:a": (1.5, 2.0, 3.0), "P:b": (5.0, 5.0, 5.0)}, ["P:b"])
        self.assertEqual(h["t"], [100 * H, 101 * H])
        self.assertEqual(h["rates"]["P:b"]["r72"], [None, 5.0])          # watched from its first display
        self.assertEqual(h["rates"]["P:a"]["r72"], [1.0, 1.5])           # still watched after it left the list
        h = LS.update_history(h, 101 * H, {"P:a": (9.0, 2.0, 3.0), "P:b": (5.0, 5.0, 5.0)}, [])
        self.assertEqual((h["t"], h["rates"]["P:a"]["r72"]), ([100 * H, 101 * H], [1.0, 9.0]))   # same t replaced
        h = LS.update_history(h, (101 + LS.HOURS) * H, {"P:b": (1.0, 1.0, 1.0)}, ["P:b"])
        self.assertEqual(h["t"], [101 * H, (101 + LS.HOURS) * H])        # older than 168 h dropped
        self.assertNotIn("P:a", h["rates"])                              # not displayed for 168 h


class BuildSnapshotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.en = os.path.join(cls.dir, "en")
        write_stream(cls.en)
        cls.eng, cls.reader = GkgEngine(FAST), SlotReader()
        feed(cls.eng, cls.reader, cls.en, range(SLOTS - 8))
        cls.now = START + (SLOTS - 8) * 900
        cls.snap = LS.build_snapshot(cls.eng, cls.en, cls.now)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir)

    def test_tabs(self):
        s = self.snap
        self.assertEqual(s["t"], int(self.eng.detection["t"]))
        new, trend = s["tabs"]["new"], s["tabs"]["trend"]
        self.assertEqual((new["status"], trend["status"]), ("ok", "ok"))
        keys = [r["key"] for r in new["rows"]["all"]]
        self.assertEqual(keys[0], "P:burst bob")                # highest lift first
        r = new["rows"]["P"][0]
        self.assertTrue(r["in_top_k"])
        self.assertGreater(r["lift"], 1.0)
        self.assertGreaterEqual(r["articles_72h"], 2)
        self.assertEqual(new["rows"]["O"], [])
        for row in trend["rows"]["all"]:
            self.assertIn(row["group"], ("rising", "cooling", "steady"))
            self.assertEqual(row["label"], row["group"])
        self.assertIn("P:steady sam", [x["key"] for x in s["tabs"]["major"]["rows"]["all"]])

    def test_evidence_and_hourly(self):
        s = self.snap
        ev = s["evidence"]["P:burst bob"]
        fed_to = SLOTS - 8                                   # files up to ``now`` (inclusive) are read
        n_burst = 3 * (fed_to - BURST_FROM + 1)
        self.assertEqual(ev["total"], n_burst)
        self.assertEqual(len(ev["idx"]), LS.EVIDENCE_LIMIT)
        arts = [s["articles_index"][str(i)] for i in ev["idx"]]
        self.assertEqual([a["ts"] for a in arts], sorted((a["ts"] for a in arts), reverse=True))
        self.assertEqual(sum(s["hourly"]["counts"]["P:burst bob"]), n_burst)
        self.assertEqual(len(s["hourly"]["counts"]["P:burst bob"]), LS.HOURS)
        self.assertEqual(s["evidence"]["P:steady sam"]["total"], fed_to + 1 + n_burst)   # duplicate URLs dropped
        row = next(r for r in s["tabs"]["new"]["rows"]["all"] if r["key"] == "P:burst bob")
        self.assertEqual(row["evidence"], n_burst)

    def test_warming_up_has_no_rows(self):
        eng = GkgEngine(GkgEngineConfig(top_m=50, evidence_top=10))
        feed(eng, SlotReader(), self.en, range(SLOTS - 8))
        s = LS.build_snapshot(eng, self.en, self.now)
        new, trend = s["tabs"]["new"], s["tabs"]["trend"]
        self.assertEqual((new["status"], new["rows"]["all"]), ("warming_up", []))
        self.assertEqual(new["label_ko"], "준비 중 (6일 남음)")       # about 1.9 days of 7 elapsed
        self.assertEqual(trend["label_ko"], "준비 중 (20일 남음)")
        self.assertEqual(trend["rows"]["all"], [])

    def test_history_carried_over(self):
        eng, reader = GkgEngine(FAST), SlotReader()
        feed(eng, reader, self.en, range(SLOTS - 8))
        s1 = LS.build_snapshot(eng, self.en, self.now)
        same = LS.build_snapshot(eng, self.en, self.now, json.loads(json.dumps(s1)))
        self.assertEqual(len(same["history"]["t"]), 1)
        feed(eng, reader, self.en, range(SLOTS - 8, SLOTS))
        s2 = LS.build_snapshot(eng, self.en, START + SLOTS * 900, json.loads(json.dumps(s1)))
        self.assertEqual(s2["history"]["t"], [s1["t"], s2["t"]])
        self.assertGreater(s2["t"], s1["t"])
        r = LS.LiveReader(s2)
        ser = r.series(["P:burst bob"])
        self.assertEqual(len(ser["series"]["P:burst bob"]["r168"]), 2)
        self.assertEqual(r.rates_at("P:burst bob")["r72"], ser["series"]["P:burst bob"]["r72"][-1])

    def test_reader_and_offline_answer(self):
        r = LS.LiveReader(json.loads(json.dumps(self.snap)))
        snap = r.snapshot()
        self.assertEqual(r.find_row(snap, "P:burst bob")["tab"], "new")
        ev = r.evidence("P:burst bob", limit=5)
        self.assertEqual(len(ev["articles"]), 5)
        self.assertEqual(r.evidence("P:nobody"), {"tracked": False, "articles": [], "total": 0})
        self.assertEqual([e["kind"] for e in r.key_events("P:burst bob")], ["first"])
        co = r.cooccurring("P:burst bob")
        self.assertEqual(co["keys"][0][0], "P:steady sam")
        from trendpulse.gkg_agent import ask
        with mock.patch.dict(os.environ, NO_KEYS):
            out = ask(r, "burst bob 왜 늘었어?")
        self.assertEqual((out["mode"], out["key"]), ("offline", "P:burst bob"))
        self.assertTrue(out["citations"])
        self.assertTrue(all(c["valid"] for c in out["citations"]))
        self.assertTrue(out["citations"][0]["url"].startswith("https://b"))


class LiveTabApiTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.snap = os.path.join(self.dir, "snapshot.json")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def client(self, demo=False):
        return app_gkg.create_live_app(os.path.join(self.dir, "cards.json"), os.path.join(self.dir, "status.json"),
                                       snapshot_path=self.snap, demo=demo).test_client()

    def test_waiting_and_errors(self):
        c = self.client()
        self.assertEqual(c.get("/api/live/tab?tab=new").get_json()["status"], "waiting")
        self.assertEqual(c.get("/api/live/key?key=P:a").get_json()["status"], "waiting")
        self.assertEqual(c.post("/api/live/ask", json={"question": "x"}).get_json()["status"], "waiting")
        self.assertEqual(c.get("/api/live/tab?tab=major").status_code, 400)
        self.assertEqual(c.get("/api/live/tab?tab=new&kind=X").status_code, 400)
        self.assertEqual(c.get("/api/live/key?key=nope").status_code, 400)
        self.assertEqual(c.get("/api/live/series").status_code, 400)
        self.assertEqual(c.post("/api/live/ask", json={}).status_code, 400)

    def test_tabs_key_series_ask_from_file(self):
        C.write_json_atomic(self.snap, LS.demo_snapshot(START))
        c = self.client()
        d = c.get("/api/live/tab?tab=new&kind=P").get_json()
        self.assertEqual((d["status"], d["demo"]), ("ok", False))
        self.assertTrue(d["rows"] and all(r["kind"] == "P" for r in d["rows"]))
        self.assertIn("lift", d["rows"][0])
        d = c.get("/api/live/tab?tab=trend").get_json()
        self.assertEqual({r["group"] for r in d["rows"]}, {"rising", "cooling", "steady"})
        key = d["rows"][0]["key"]
        k = c.get("/api/live/key?full=1&key=" + key).get_json()
        self.assertEqual((k["row"]["tab"], k["evidence"]["total"]), ("trend", 30))
        self.assertEqual(len(k["hourly"]["counts"][key]), LS.HOURS)
        self.assertEqual(len(k["series"]["t"]), 48)
        self.assertIn("entries", k)
        s = c.get("/api/live/series?key=" + key).get_json()
        self.assertEqual((len(s["t"]), list(s["hourly"]["counts"])), (48, [key]))
        with mock.patch.dict(os.environ, NO_KEYS):
            a = c.post("/api/live/ask", json={"question": "왜 많이 나와?", "key": key}).get_json()
        self.assertEqual(a["mode"], "offline")
        self.assertTrue(a["citations"] and all(x["valid"] for x in a["citations"]))
        # a newer file is picked up without restarting the app
        snap = read_json(self.snap)
        snap["tabs"]["new"].update(LS.readiness("warming_up", 3.5, 7.0))
        snap["tabs"]["new"]["rows"] = {k: [] for k in ("all", "P", "O", "L")}
        snap["built_utc"] = "later"
        C.write_json_atomic(self.snap, snap)
        d = c.get("/api/live/tab?tab=new").get_json()
        self.assertEqual((d["status"], d["label_ko"], d["rows"]), ("warming_up", "준비 중 (4일 남음)", []))

    def test_demo_and_page(self):
        c = self.client(demo=True)
        d = c.get("/api/live/tab?tab=new").get_json()
        self.assertTrue(d["demo"] and d["rows"])
        self.assertTrue(c.get("/api/live/tab?tab=trend").get_json()["rows"])
        with mock.patch.dict(os.environ, NO_KEYS):
            self.assertTrue(c.post("/api/live/ask", json={"question": "지금 이슈는?"}).get_json()["demo"])
        html = c.get("/").get_data(as_text=True)
        for s in ('id="tabNew"', 'id="tabTrend"', 'id="askForm"', "DEMO 데이터"):
            self.assertIn(s, html)


class RecheckDefaultOffTest(unittest.TestCase):
    def test_google_news_recheck_is_off_by_default_and_warns_when_on(self):
        import gkg_live_update as U
        self.assertEqual(U.build_parser().parse_args([]).recheck_max, 0)
        self.assertIsNone(U.recheck_warning(0))
        warn = U.recheck_warning(U.build_parser().parse_args(["--recheck-max", "5"]).recheck_max)
        self.assertIn("news.google.com robots.txt", warn)
        self.assertIn("자동 접근 금지 소지가 있음", warn)


class WriteCardsSnapshotTest(unittest.TestCase):
    def test_update_writes_snapshot_atomically(self):
        import gkg_live_update as U
        out = tempfile.mkdtemp()
        try:
            en = os.path.join(out, "en")
            write_stream(en)
            eng, reader = GkgEngine(FAST), SlotReader()
            feed(eng, reader, en, range(SLOTS))
            last = datetime.fromtimestamp(START + (SLOTS - 1) * 900, timezone.utc).strftime("%Y%m%d%H%M%S")
            save_state(os.path.join(out, "state", "en.pkl"), eng, reader,
                       {"stream": "en", "last_slot": last, "slots_fed": SLOTS, "slots_missing": 0})
            res = U.write_cards(out, {}, recheck_max=0, now=START + SLOTS * 900)
            self.assertIsNone(res["snapshot_error"])
            snap = read_json(os.path.join(out, "snapshot.json"))
            self.assertEqual(snap["tabs"]["new"]["status"], "ok")
            self.assertFalse(os.path.exists(os.path.join(out, "snapshot.json.tmp")))
            status = read_json(os.path.join(out, "status.json"))
            self.assertEqual(status["snapshot"]["new_status"], "ok")
            self.assertIsNone(status["cards_error"])             # cards need only the en state (2026-12-01)
            self.assertTrue(os.path.exists(os.path.join(out, "cards.json")))
            # second run carries the rate history over
            res = U.write_cards(out, {}, recheck_max=0, now=START + SLOTS * 900)
            self.assertIsNone(res["snapshot_error"])
        finally:
            shutil.rmtree(out)


if __name__ == "__main__":
    unittest.main()
