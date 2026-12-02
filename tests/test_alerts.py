"""Natural-language keyword alerts: parsing, validation, evaluation on a stream, API. No network."""
from __future__ import annotations

import json
import os
import unittest
from datetime import date, timedelta
from unittest import mock

from trendpulse.features.alerts import TrendEngineSource, core as al
from trendpulse.data import Article
from trendpulse.engine import EngineConfig, TrendEngine
from trendpulse.text import phrases, tokenize

FRUIT = ["apple", "banana", "cherry", "grape", "lemon", "mango", "peach", "plum"]


def stream(days: int = 16, zephyr_from: int = 8, zephyr_per_day: int = 6) -> list[Article]:
    """10 filler headlines a day; from day ``zephyr_from`` a new topic appears."""
    arts, start = [], date(2016, 1, 1)
    for d in range(days):
        day = (start + timedelta(days=d)).isoformat()
        heads = [" ".join(FRUIT[(d + i + j) % len(FRUIT)].title() for j in range(3)) for i in range(10)]
        if d >= zephyr_from:
            heads += [f"Zephyr Arrives In Town {i}" for i in range(zephyr_per_day)]
        for h in heads:
            arts.append(Article(len(arts), day, h, "", "NEWS", f"https://x/{len(arts)}",
                                tuple(tokenize(h)), tuple(phrases(h))))
    return arts


def engine(**cfg) -> TrendEngine:
    base = dict(k=5, snapshot_every=4, phrases=False, half_life_days=3.0, warmup_factor=0.0)
    base.update(cfg)
    eng = TrendEngine(stream(), EngineConfig(**base))
    eng.reset(start_date="2016-01-01")
    return eng


def run(eng: TrendEngine, until: str = "2016-01-16") -> None:
    while not eng.finished and (eng.now < 0 or eng.articles[eng.now].date < until):
        eng.step(7)


class ParseOfflineTest(unittest.TestCase):
    def p(self, text):
        return al.parse(text, k_max=20, use_llm=False)

    def test_top_entry_with_deadline(self):
        r = self.p("trump가 3일 안에 Top 10에 처음 들어오면 알려줘")["rule"]
        self.assertEqual((r["trigger"], r["keywords"], r["top"], r["first_only"], r["within_days"]),
                         ("top_entry", ["trump"], 10, True, 3))

    def test_hours_round_up_and_korean_dictionary(self):
        res = self.p("트럼프가 36시간 안에 급상승하면")
        self.assertEqual(res["rule"]["within_days"], 2)
        self.assertEqual(res["rule"]["trigger"], "burst")
        self.assertEqual(res["rule"]["keywords"], ["trump"])
        self.assertTrue(any("오프라인 사전" in w for w in res["warnings"]))

    def test_mentions_window_is_not_a_deadline(self):
        r = self.p("'white house'가 최근 7일 동안 5건 이상 나오면")["rule"]
        self.assertEqual((r["trigger"], r["keywords"], r["min_count"], r["window_days"], r["within_days"]),
                         ("mentions", ["white house"], 5, 7, None))

    def test_month_range_and_from(self):
        r = self.p("2016년 2월에 scalia가 top 5에 들면")["rule"]
        self.assertEqual((r["active_from"], r["active_to"], r["top"]), ("2016-02-01", "2016-02-29", 5))
        r = self.p("2016년 3월부터 'scalia'가 top 5에 들면")["rule"]
        self.assertEqual((r["active_from"], r["active_to"]), ("2016-03-01", None))

    def test_any_keyword_needs_explicit_words(self):
        with self.assertRaises(al.RuleError):
            self.p("the 가 top 3 에 들면")
        r = self.p("어떤 키워드든 top 3에 처음 들어오면 2일에 한 번만")["rule"]
        self.assertEqual((r["keywords"], r["cooldown_days"], r["daily_cap"]), ([], 2, 3))

    def test_english_sentence(self):
        r = self.p("alert me when Obama enters the top 5 within 2 days")["rule"]
        self.assertEqual((r["keywords"], r["top"], r["within_days"]), (["obama"], 5, 2))


class ValidateTest(unittest.TestCase):
    def test_keywords_follow_the_tokenizer(self):
        rule, w = al.validate({"keywords": ["Trump's", "U.S.", "White House", "트럼프"]}, 20)
        self.assertEqual(rule.keywords, ["trump", "u.s.", "white house"])
        self.assertTrue(any("영어" in x for x in w))

    def test_unfixable_input_is_refused(self):
        for raw in ({"trigger": "sentiment"}, {"keywords": ["the"]}, {"keywords": ["one two three"]},
                    {"trigger": "mentions"}, {"active_from": "2016-13-01"},
                    {"keywords": ["x1"], "active_from": "2016-03-01", "active_to": "2016-02-01"}):
            with self.assertRaises(al.RuleError, msg=raw):
                al.validate(raw, 20)

    def test_out_of_range_values_are_clamped_with_a_warning(self):
        rule, w = al.validate({"keywords": ["scalia"], "top": 99, "cooldown_days": -3}, 20)
        self.assertEqual((rule.top, rule.cooldown_days), (20, 0))
        self.assertEqual(len(w), 2)

    def test_burst_defaults_and_vocabulary_warning(self):
        rule, w = al.validate({"trigger": "burst", "keywords": ["zzzunknown"]}, 20, vocab={"scalia"})
        self.assertEqual(rule.min_evidence, 5)
        self.assertTrue(any("한 번도 없는" in x for x in w))


class ParseLlmTest(unittest.TestCase):
    prov = {"name": "glm", "label": "GLM", "base": "https://api.z.ai/api/paas/v4", "model": "glm-4.7-flash",
            "key": "k", "forced_tools": False, "json_mode": True, "extra": {}, "timeout": 5}

    def test_model_output_is_validated_and_unsupported_parts_reported(self):
        def post(url, key, body, timeout=60):
            self.assertEqual(body["response_format"], {"type": "json_object"})
            self.assertEqual(body["temperature"], 0)
            reply = {"trigger": "top_entry", "keywords": ["Trump", "트럼프"], "top": 10, "within_days": 3,
                     "unsupported": ["부정적인 기사만"]}
            return {"choices": [{"message": {"content": json.dumps(reply, ensure_ascii=False)}}]}

        res = al.parse("트럼프 부정 기사가 3일 안에 top 10 들면", 20, prov=self.prov, post=post)
        self.assertEqual(res["parser"], "glm")
        self.assertEqual(res["rule"]["keywords"], ["trump"])
        self.assertTrue(any("부정적인 기사만" in w for w in res["warnings"]))

    def test_model_failure_falls_back_to_offline_parser(self):
        def boom(url, key, body, timeout=60):
            raise TimeoutError("slow")

        res = al.parse("scalia가 top 5에 들면", 20, prov=self.prov, post=boom)
        self.assertEqual(res["parser"], "offline")
        self.assertTrue(any("GLM 해석 실패" in w for w in res["warnings"]))


class EvaluateTest(unittest.TestCase):
    def book(self, eng):
        return al.AlertBook(TrendEngineSource(eng)).attach()

    def test_top_entry_fires_once_when_the_topic_appears(self):
        eng = engine()
        book = self.book(eng)
        book.add({"keywords": ["zephyr"], "top": 5})
        run(eng)
        hits = [a for a in book.alerts if a["keyword"] == "zephyr"]
        self.assertEqual(len(hits), 1)
        self.assertGreaterEqual(hits[0]["date"], "2016-01-09")
        self.assertEqual(hits[0]["news"][0]["headline"][:6], "Zephyr")

    def test_word_hidden_by_its_phrase_follows_the_phrase(self):
        eng = engine(phrases=True)
        book = self.book(eng)
        book.add({"keywords": ["zephyr"], "top": 5})
        run(eng)
        shown = [w for _, _, top in eng.rank_snaps for w, _ in top]
        self.assertNotIn("zephyr", shown)                  # absorbed into "zephyr arrives"
        self.assertEqual(len(book.alerts), 1)
        self.assertIn("zephyr arrives", book.alerts[0]["detail"])

    def test_boundary_flapping_does_not_realert(self):
        eng = engine(new_entry_gap=1000)
        book = self.book(eng)
        book.add({"keywords": [], "top": 3, "cooldown_days": 0, "daily_cap": 50})
        run(eng)
        keys = [a["keyword"] for a in book.alerts]
        self.assertEqual(len(keys), len(set(keys)))

    def test_result_does_not_depend_on_step_size(self):
        dates = []
        for step in (1, 7, 200):
            eng = engine()
            book = self.book(eng)
            book.add({"keywords": ["zephyr"], "top": 5})
            while not eng.finished:
                eng.step(step)
            dates.append([a["date"] for a in book.alerts])
        self.assertEqual(dates[0], dates[1])
        self.assertEqual(dates[0], dates[2])

    def test_deadline_expires_before_the_topic(self):
        eng = engine()
        book = self.book(eng)
        rule, _ = book.add({"keywords": ["zephyr"], "top": 5, "within_days": 3})
        run(eng)
        self.assertEqual(list(book.alerts), [])
        self.assertEqual(book.status(rule), "기한 만료")

    def test_active_window(self):
        eng = engine()
        book = self.book(eng)
        rule, _ = book.add({"trigger": "mentions", "keywords": ["zephyr"], "min_count": 6, "window_days": 1,
                            "active_from": "2016-01-12"})
        run(eng, "2016-01-11")
        self.assertEqual(list(book.alerts), [])
        self.assertEqual(book.status(rule), "대기")
        run(eng)
        self.assertEqual([a["date"] for a in book.alerts][:1], ["2016-01-12"])

    def test_mentions_fires_when_crossing_and_cooldown(self):
        eng = engine()
        book = self.book(eng)
        book.add({"trigger": "mentions", "keywords": ["zephyr"], "min_count": 10, "window_days": 3,
                  "cooldown_days": 30})
        run(eng)
        self.assertEqual(len(book.alerts), 1)
        self.assertGreaterEqual(book.alerts[0]["count"], 10)

    def test_already_inside_is_reported_at_arming(self):
        eng = engine()
        run(eng, "2016-01-05")
        book = self.book(eng)
        top_word = eng.rank_snaps[-1][2][0][0]
        _, warnings = book.add({"keywords": [top_word], "top": 5})
        self.assertTrue(any("이미 Top 5 안" in w for w in warnings))

    def test_any_keyword_daily_cap(self):
        eng = engine()
        book = self.book(eng)
        rule, _ = book.add({"keywords": [], "top": 5, "daily_cap": 1, "cooldown_days": 0})
        run(eng)
        per_day = {}
        for a in book.alerts:
            per_day[a["date"]] = per_day.get(a["date"], 0) + 1
        self.assertTrue(per_day)
        self.assertLessEqual(max(per_day.values()), 1)

    def test_restart_rearms_rules(self):
        eng = engine()
        book = self.book(eng)
        rule, _ = book.add({"keywords": ["zephyr"], "top": 5})
        run(eng)
        eng.reset(start_date="2016-01-03")
        self.assertEqual(rule.armed_date, "2016-01-02")    # the article before the new start
        run(eng)
        self.assertEqual(len([a for a in book.alerts if a["keyword"] == "zephyr"]), 2)

    def test_noisy_rule_cannot_push_out_another_rules_alerts(self):
        eng = engine()
        book = self.book(eng)
        book.add({"keywords": ["zephyr"], "top": 5})
        book.add({"keywords": [], "top": 5, "cooldown_days": 0, "daily_cap": 50})
        with mock.patch.object(al, "MAX_ALERTS_PER_RULE", 2):
            run(eng)
        kept = [a["keyword"] for a in book.alerts if a["rule_id"] == 1]
        self.assertEqual(kept, ["zephyr"])
        self.assertLessEqual(len([a for a in book.alerts if a["rule_id"] == 2]), 2)

    def test_remove(self):
        eng = engine()
        book = self.book(eng)
        rule, _ = book.add({"keywords": ["zephyr"]})
        self.assertTrue(book.remove(rule.id))
        self.assertFalse(book.remove(rule.id))
        run(eng)
        self.assertEqual(list(book.alerts), [])


class AlertApiTest(unittest.TestCase):
    def setUp(self):
        import app as app_module
        self.client = app_module.create_app(stream(), start_date="2016-01-01").test_client()

    def test_parse_add_step_list_delete(self):
        with mock.patch.dict(os.environ, {"ZAI_API_KEY": "", "UPSTAGE_API_KEY": "", "LLM_API_KEY": ""}):
            r = self.client.post("/api/alerts/parse", json={"text": "zephyr가 top 10에 들어오면 알려줘"})
        self.assertEqual(r.status_code, 200, r.get_json())
        parsed = r.get_json()
        self.assertEqual(parsed["parser"], "offline")
        self.assertIn("zephyr", parsed["description"])
        r = self.client.post("/api/alerts/rules", json={"rule": parsed["rule"]})
        self.assertEqual(r.status_code, 200)
        rid = r.get_json()["added"]
        self.client.post("/api/step", json={"n": 20000})
        data = self.client.get("/api/alerts?since=0").get_json()
        self.assertEqual([a["keyword"] for a in data["alerts"]], ["zephyr"])
        self.assertEqual(self.client.get(f"/api/alerts?since={data['last_id']}").get_json()["alerts"], [])
        self.assertEqual(self.client.delete(f"/api/alerts/rules/{rid}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/alerts/rules/{rid}").status_code, 404)

    def test_bad_input(self):
        self.assertEqual(self.client.post("/api/alerts/parse", json={"text": ""}).status_code, 400)
        self.assertEqual(self.client.post("/api/alerts/rules", json={"rule": {"trigger": "x"}}).status_code, 400)
        self.assertEqual(self.client.get("/api/alerts?since=a").status_code, 400)


if __name__ == "__main__":
    unittest.main()
