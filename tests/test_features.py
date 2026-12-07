"""Feature modules attach to any Flask app: a bare host, a non-HuffPost source, custom prefixes."""
from __future__ import annotations

import os
import unittest
from unittest import mock

from flask import Flask, render_template_string

from trendpulse import features
from trendpulse.features import alerts, site_keywords
from tests.test_alerts import engine, run, stream

NO_KEYS = {"ZAI_API_KEY": "", "UPSTAGE_API_KEY": "", "LLM_API_KEY": ""}


class FakeSource:
    """The smallest AlertSource: what a GDELT engine would have to provide."""
    top_max = 10
    reentry_gap = 2

    def __init__(self):
        self.fns, self.t, self.date, self.top = [], 0, "2026-11-25", []

    def subscribe(self, fn):
        self.fns.append(fn)

    def clock(self):
        return self.t, self.date

    def current_top(self):
        return list(self.top)

    def bursts(self):
        return [{"keyword": "gaza", "lift": 4.0, "evidence": 9, "excess": 5.0}]

    def mentions(self, keyword, days):
        return 7 if keyword == "gaza" else 0

    def evidence(self, keyword):
        return 9

    def related(self, keyword, limit):
        return [{"id": 1, "headline": "Gaza ceasefire talks", "link": "https://example.org/1"}][:limit]

    def vocab(self):
        return None

    def snapshot(self, top, live=True):
        self.top, self.t = top, self.t + 1
        for fn in self.fns:
            fn(top, live)


class BareHostTest(unittest.TestCase):
    def setUp(self):
        self.src = FakeSource()
        self.app = Flask(__name__)
        self.book = alerts.install(self.app, self.src)
        site_keywords.install(self.app)
        self.client = self.app.test_client()

    def test_alerts_work_on_a_source_that_is_not_trend_engine(self):
        for rule in ({"trigger": "top_entry", "keywords": ["gaza"], "top": 5},
                     {"trigger": "burst", "keywords": ["gaza"]},
                     {"trigger": "mentions", "keywords": ["gaza"], "min_count": 5, "window_days": 3}):
            r = self.client.post("/api/alerts/rules", json={"rule": rule})
            self.assertEqual(r.status_code, 200, r.get_json())
        self.src.snapshot([("gaza", 3.0), ("talks", 2.0)])
        got = self.client.get("/api/alerts?since=0").get_json()["alerts"]
        self.assertEqual(sorted(a["detail"].split()[0] for a in got), ["Top", "급상승", "최근"])
        self.assertEqual(got[0]["news"][0]["headline"], "Gaza ceasefire talks")
        self.assertEqual(got[0]["date"], "2026-11-25")

    def test_parse_and_info_need_no_host_routes(self):
        with mock.patch.dict(os.environ, NO_KEYS):
            info = self.client.get("/api/alerts/info").get_json()
            parsed = self.client.post("/api/alerts/parse", json={"text": "'gaza'가 Top 5에 들어오면"}).get_json()
            site = self.client.get("/api/site/info").get_json()
        self.assertEqual((info["llm"]["enabled"], info["top_max"]), (False, 10))
        self.assertEqual(parsed["rule"]["keywords"], ["gaza"])
        self.assertFalse(site["llm"]["enabled"])

    def test_assets_are_served_and_emitted(self):
        with self.app.test_request_context("/"):
            html = render_template_string("{{ tp_feature_styles() }}\n{{ tp_feature_scripts() }}")
        self.assertIn('href="/features/alerts/static/alerts.css?v=', html)
        self.assertIn('data-api="/api/alerts"', html)
        self.assertIn('data-api="/api/site"', html)
        self.assertEqual(features.installed(self.app), ["tp_alerts", "tp_site"])
        for path in ("/features/alerts/static/alerts.js", "/features/alerts/static/alerts.css",
                     "/features/site/static/site.js", "/features/site/static/site.css"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)
            r.close()


class PrefixTest(unittest.TestCase):
    def test_custom_api_prefix_reaches_the_script_tag(self):
        app = Flask(__name__)
        alerts.install(app, FakeSource(), api="/api/gal/alerts")
        client = app.test_client()
        self.assertEqual(client.get("/api/gal/alerts").status_code, 200)
        self.assertEqual(client.get("/api/alerts").status_code, 404)
        with app.test_request_context("/"):
            self.assertIn('data-api="/api/gal/alerts"', render_template_string("{{ tp_feature_scripts() }}"))


class EngineListenersTest(unittest.TestCase):
    def test_two_books_on_one_engine_both_fire(self):
        eng = engine()
        books = [alerts.AlertBook(alerts.TrendEngineSource(eng)).attach() for _ in range(2)]
        for b in books:
            b.add({"keywords": ["zephyr"], "top": 5})
        run(eng)
        self.assertEqual([[a["keyword"] for a in b.alerts] for b in books], [["zephyr"], ["zephyr"]])


class DashboardTest(unittest.TestCase):
    def test_dashboard_has_mount_points_not_cards(self):
        import app as app_module
        html = app_module.create_app(stream(), start_date="2016-01-01").test_client().get("/").get_data(as_text=True)
        for s in ('data-tp-feature="alerts"', 'data-tp-feature="site"',
                  "/features/alerts/static/alerts.js", "/features/site/static/site.css"):
            self.assertIn(s, html)
        self.assertNotIn('id="alertCard"', html)          # the card is built by alerts.js
        self.assertLess(html.index("static/app.js"), html.index("alerts.js"))


if __name__ == "__main__":
    unittest.main()
