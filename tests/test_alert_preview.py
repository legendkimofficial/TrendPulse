"""Alert preview (backtest on a copy of the stream) and pause/resume."""
from __future__ import annotations

import unittest

import app as app_module
from trendpulse.features.alerts import TrendEngineSource, core as al
from tests.test_alerts import engine, run, stream


class PreviewTest(unittest.TestCase):
    def test_preview_matches_what_the_live_rule_would_fire(self):
        eng = engine()
        live = al.AlertBook(TrendEngineSource(eng)).attach()
        live.add({"keywords": ["zephyr"], "top": 5})           # armed at the start, for comparison
        run(eng)
        expected = [(a["date"], a["keyword"]) for a in live.alerts]
        state_before = (eng.now, len(eng.rank_snaps), len(live.alerts))

        res = al.backtest(TrendEngineSource(eng), {"keywords": ["zephyr"], "top": 5}, days=15)
        self.assertEqual(res["count"], 1)
        self.assertEqual([(a["date"], a["keyword"]) for a in res["alerts"]], expected)
        self.assertEqual((eng.now, len(eng.rank_snaps), len(live.alerts)), state_before)   # live untouched

    def test_preview_starts_like_a_restart_with_warm_up(self):
        # The copy restarts the replay `days` ago, warm-up included (the dashboard default), so a
        # topic that was already trending then is inside the Top N when the rule is armed.
        eng = engine(warmup_factor=2.0)
        run(eng)
        res = al.backtest(TrendEngineSource(eng), {"keywords": ["zephyr"], "top": 5}, days=3)
        self.assertEqual((res["from"], res["count"]), ("2016-01-13", 0))
        self.assertEqual(res["to"], eng.articles[eng.now].date)
        with self.assertRaises(al.RuleError):
            al.backtest(TrendEngineSource(eng), {"trigger": "nope"}, days=3)

    def test_engine_without_replay(self):
        class NoReplay:
            pass
        with self.assertRaises(al.RuleError):
            al.backtest(NoReplay(), {"keywords": ["zephyr"]}, days=3)


class PauseTest(unittest.TestCase):
    def test_paused_rule_stays_quiet_and_resume_does_not_replay_entries(self):
        eng = engine()
        book = al.AlertBook(TrendEngineSource(eng)).attach()
        rule, _ = book.add({"keywords": ["zephyr"], "top": 5})
        self.assertTrue(book.pause(rule.id, True))
        self.assertEqual(book.status(rule), "일시 중지")
        run(eng, until="2016-01-14")                            # zephyr enters (2016-01-12) while paused
        self.assertEqual(book.alerts, [])
        book.pause(rule.id, False)
        run(eng)
        self.assertEqual(book.alerts, [])                       # it was already inside when resumed
        self.assertFalse(book.pause(999, True))


class PreviewApiTest(unittest.TestCase):
    def setUp(self):
        self.c = app_module.create_app(stream(), start_date="2016-01-01").test_client()

    def test_preview_and_pause_endpoints(self):
        self.assertEqual(self.c.post("/api/alerts/backtest", json={"rule": {"keywords": ["zephyr"]}}).status_code, 409)
        self.c.post("/api/step", json={"n": 20000})
        r = self.c.post("/api/alerts/backtest", json={"rule": {"keywords": ["zephyr"], "top": 10}, "days": 15})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["count"], 1)
        self.assertEqual(self.c.get("/api/alerts?since=0").get_json()["alerts"], [])   # preview arms nothing
        self.assertEqual(self.c.post("/api/alerts/backtest", json={"rule": {"trigger": "x"}}).status_code, 400)
        self.assertEqual(self.c.post("/api/alerts/backtest", json={"rule": {"keywords": ["zephyr"]}, "days": "1e400"}).status_code, 400)

        rid = self.c.post("/api/alerts/rules", json={"rule": {"keywords": ["zephyr"]}}).get_json()["added"]
        r = self.c.post(f"/api/alerts/rules/{rid}/pause", json={"paused": True})
        self.assertEqual([x["status"] for x in r.get_json()["rules"]], ["일시 중지"])
        r = self.c.post(f"/api/alerts/rules/{rid}/pause", json={"paused": False})
        self.assertNotEqual(r.get_json()["rules"][0]["status"], "일시 중지")
        self.assertEqual(self.c.post("/api/alerts/rules/999/pause", json={"paused": True}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
