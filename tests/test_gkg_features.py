"""The shared feature modules operate on GKG snapshots without hidden network work."""
import copy
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

import app_gkg
from trendpulse.features.alerts.core import AlertBook, RuleError
from trendpulse.gkg_alerts import GkgAlertSource
from trendpulse.gkg_live_snapshot import LiveReader

H, D = 3600, 86400
NOW = 1800000000


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def snapshot(t=NOW, names=("supreme court",), *, built=None, status="ok"):
    rows = []
    evidence, articles, hourly = {}, {}, {}
    for i, name in enumerate(names, 1):
        key = "O:" + name
        rows.append({"key": key, "name": name, "kind": "O", "score": 100 / i,
                     "rate": 3 / i, "label": "new", "label_ko": "신규", "lift": 4,
                     "articles_72h": 12, "outlets": 5, "evidence": 20})
        evidence[key] = {"total": 20, "idx": [i]}
        articles[str(i)] = {"idx": i, "ts": t - H, "domain": "example.org",
                            "url": f"https://example.org/{i}", "title": f"News about {name}", "keys": [key]}
        hourly[key] = [1, 2, 4, 8]
    kinds = {"all": rows, "O": rows, "P": [], "L": []}
    tabs = {tab: {"status": status, "window": "168h", "rows": copy.deepcopy(kinds)}
            for tab in ("major", "new", "trend")}
    return {"t": t, "t_utc": iso(t), "built_utc": iso(t if built is None else built),
            "articles": 100, "tabs": tabs, "evidence": evidence, "articles_index": articles,
            "hourly": {"start": t - 2 * H, "step": H, "counts": hourly},
            "history": {"t": [], "rates": {}}, "events": []}


class GkgAlertSourceTest(unittest.TestCase):
    def setUp(self):
        self.latest = [LiveReader(snapshot())]
        self.source = GkgAlertSource(lambda: self.latest[0])

    def publish(self, **kwargs):
        self.latest[0] = LiveReader(snapshot(**kwargs))
        self.source.refresh()

    def test_new_snapshot_is_evaluated_once_without_duplicate_alerts(self):
        book = AlertBook(self.source).attach()
        book.add({"keywords": ["zephyr"], "trigger": "top_entry", "top": 10})
        self.publish(t=NOW + H, names=("zephyr", "supreme court"))
        self.assertEqual([a["keyword"] for a in book.alerts], ["zephyr"])
        self.source.refresh()
        self.publish(t=NOW + 2 * H, names=("zephyr", "supreme court"))
        self.assertEqual(len(book.alerts), 1)

    def test_rewind_rearms_even_when_snapshot_was_built_later(self):
        events = []
        self.source.subscribe(lambda top, live: events.append(live))
        self.publish(t=NOW + H, built=NOW + 2 * H)
        self.publish(t=NOW - H, built=NOW + 3 * H)
        self.assertEqual(events, [True, False])

    def test_warmup_snapshot_does_not_create_exit_entry(self):
        book = AlertBook(self.source).attach()
        book.add({"keywords": ["supreme court"], "trigger": "top_entry", "top": 10})
        self.publish(t=NOW + H, names=(), status="warming_up")
        self.publish(t=NOW + 2 * H)
        self.assertEqual(book.alerts, [])

    def test_continuously_ranked_entity_does_not_alert_again_next_day(self):
        book = AlertBook(self.source).attach()
        book.add({"keywords": ["supreme court"], "trigger": "top_entry", "top": 10})
        self.publish(t=NOW + H)
        self.publish(t=NOW + D + H)
        self.assertEqual(book.alerts, [])

    def test_real_exit_then_reentry_fires(self):
        book = AlertBook(self.source).attach()
        book.add({"keywords": ["supreme court"], "trigger": "top_entry", "top": 10})
        self.publish(t=NOW + H, names=("zephyr",))
        self.publish(t=NOW + 2 * H)
        self.assertEqual([a["keyword"] for a in book.alerts], ["supreme court"])

    def test_mentions_exclude_future_hour_buckets(self):
        self.assertEqual(self.source.mentions("supreme court", 1), 7)
        self.assertEqual(self.source.mentions("unknown", 1), 0)

    def test_mentions_exclude_bucket_ending_at_window_start(self):
        snap = snapshot()
        snap["hourly"] = {"start": NOW - D - H, "step": H,
                          "counts": {"O:supreme court": [100, 2] + [0] * 23 + [3, 1000]}}
        source = GkgAlertSource(lambda: LiveReader(snap))
        self.assertEqual(source.mentions("supreme court", 1), 5)

    def test_hidden_words_resolve_to_real_entity_and_evidence(self):
        self.publish(t=NOW + H, names=("donald trump", "supreme court"))
        self.assertEqual(self.source.resolve("trump"), "O:donald trump")
        self.assertEqual(self.source.evidence("trump"), 20)
        self.assertEqual(self.source.related("trump", 1)[0]["headline"], "News about donald trump")
        self.assertEqual(self.source.resolve("trum"), None)

    def test_known_multiword_entity_can_be_armed(self):
        self.publish(t=NOW + H, names=("federal bureau of investigation",))
        book = AlertBook(self.source).attach()
        rule, _ = book.add({"keywords": ["Federal Bureau of Investigation"], "top": 10})
        self.assertEqual(rule.keywords, ["federal bureau of investigation"])

    def test_no_snapshot_and_excess_history_are_refused(self):
        empty = GkgAlertSource(lambda: None)
        with self.assertRaises(RuleError):
            empty.validate_rule({"trigger": "top_entry"})
        with self.assertRaises(RuleError):
            self.source.validate_rule({"trigger": "mentions", "window_days": 30})


class GkgFeaturesApiTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = self.dir.name
        self.write("snapshot.json", snapshot())
        self.write("cards.json", {"built_utc": iso(NOW), "cards": []})
        self.write("status.json", {"updated_utc": iso(NOW), "streams": {}})

    def write(self, name, value):
        path = os.path.join(self.root, name)
        with open(path + ".tmp", "w", encoding="utf-8") as stream:
            json.dump(value, stream)
        os.replace(path + ".tmp", path)

    def app(self, frozen=False):
        return app_gkg.create_live_app(os.path.join(self.root, "cards.json"),
                                       os.path.join(self.root, "status.json"),
                                       snapshot_path=os.path.join(self.root, "snapshot.json"),
                                       frozen=frozen, frozen_root=self.root)

    def test_shared_assets_and_capability_info_are_mounted(self):
        c = self.app().test_client()
        html = c.get("/").get_data(as_text=True)
        for feature in ("alerts", "site"):
            self.assertIn(f'data-tp-feature="{feature}"', html)
            with c.get(f"/features/{feature}/static/{feature}.js") as asset:
                self.assertEqual(asset.status_code, 200)
        info = c.get("/api/alerts/info").get_json()
        self.assertEqual(info["top_max"], 20)
        self.assertFalse(info["preview"])
        self.assertIn("KST", info["description"])
        self.assertTrue(c.get("/api/site/info").get_json()["enabled"])

    def test_host_json_body_and_field_checks_apply_to_live_and_features(self):
        c = self.app().test_client()
        self.assertEqual(c.get("/api/live/status", headers={"Host": "evil.example"}).status_code, 403)
        self.assertEqual(c.post("/api/live/ask", data="question=x").status_code, 415)
        for path in ("/api/live/ask", "/api/site", "/api/alerts/parse", "/api/alerts/rules"):
            with self.subTest(path=path):
                self.assertEqual(c.post(path, json=[1]).status_code, 400)
        for field in ("question", "key"):
            with self.subTest(field=field):
                self.assertEqual(c.post("/api/live/ask", json={"question": "hello", field: [1]}).status_code, 400)

    def test_alert_api_fires_on_published_snapshot_and_can_resolve_button(self):
        c = self.app().test_client()
        result = c.post("/api/alerts/rules", json={"rule": {"keywords": ["trump"], "top": 10}})
        self.assertEqual(result.status_code, 200, result.get_json())
        self.write("snapshot.json", snapshot(NOW + H, ("donald trump", "supreme court")))
        result = c.get("/api/alerts").get_json()
        self.assertEqual([a["keyword"] for a in result["alerts"]], ["trump"])
        self.assertEqual(c.get("/api/alerts").get_json()["last_id"], result["last_id"])
        self.assertEqual(c.get("/api/live/resolve?keyword=trump").get_json()["key"], "O:donald trump")

    def test_live_rejects_mentions_beyond_available_history(self):
        c = self.app().test_client()
        response = c.post("/api/alerts/rules", json={"rule": {
            "trigger": "mentions", "keywords": ["supreme court"], "window_days": 30}})
        self.assertEqual(response.status_code, 400)
        self.assertIn("7일", response.get_json()["error"])
        self.assertEqual(c.get("/api/alerts").get_json()["rules"], [])

    def test_frozen_never_uses_network_for_ask_parser_or_site(self):
        env = {"ANTHROPIC_API_KEY": "test-secret", "LLM_PROVIDER": "claude"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("trendpulse.llm.chat", side_effect=AssertionError("model called")), \
                mock.patch("trendpulse.features.site_keywords.core.analyze", side_effect=AssertionError("site called")):
            c = self.app(frozen=True).test_client()
            self.assertFalse(c.get("/api/alerts/info").get_json()["llm"]["enabled"])
            self.assertFalse(c.get("/api/site/info").get_json()["enabled"])
            self.assertFalse(c.get("/api/live/tab?tab=new").get_json()["llm"]["enabled"])
            parsed = c.post("/api/alerts/parse", json={"text": "'supreme court'가 Top 10에 들어오면 알려줘"})
            self.assertEqual(parsed.status_code, 200, parsed.get_json())
            self.assertEqual(parsed.get_json()["parser"], "offline")
            answer = c.post("/api/live/ask", json={"question": "what is trending?"})
            self.assertEqual(answer.status_code, 200)
            self.assertEqual(answer.get_json()["mode"], "offline")
            self.assertEqual(c.post("/api/site", json={"url": "https://example.org"}).status_code, 403)

    def test_normal_mode_uses_shared_model_and_site_feature(self):
        env = {"ANTHROPIC_API_KEY": "test-secret", "LLM_PROVIDER": "claude"}
        with mock.patch.dict(os.environ, env, clear=True):
            c = self.app().test_client()
            self.assertEqual(c.get("/api/alerts/info").get_json()["llm"]["name"], "claude")
            self.assertEqual(c.get("/api/site/info").get_json()["llm"]["name"], "claude")
            self.assertEqual(c.get("/api/live/tab?tab=new").get_json()["llm"]["name"], "claude")
            with mock.patch("trendpulse.features.site_keywords.core.analyze", return_value={"ok": True}) as analyze:
                response = c.post("/api/site", json={"url": "https://example.org", "llm": True})
                self.assertEqual(response.status_code, 200)
                analyze.assert_called_once_with("https://example.org", k=20, use_llm=True)


if __name__ == "__main__":
    unittest.main()
