"""Provider selection (LLM_* / ZAI_* / UPSTAGE_*) and the GLM path of the agent. No network."""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from trendpulse import agent, llm
from trendpulse.data import Article
from trendpulse.engine import EngineConfig, TrendEngine
from trendpulse.text import phrases, tokenize


class ProviderTest(unittest.TestCase):
    def test_no_key_is_offline(self):
        self.assertIsNone(llm.provider({}))
        self.assertFalse(llm.public(None)["enabled"])

    def test_zai_defaults(self):
        p = llm.provider({"ZAI_API_KEY": "k"})
        self.assertEqual(p["name"], "glm")
        self.assertEqual(p["base"], "https://api.z.ai/api/paas/v4")
        self.assertEqual(p["model"], "glm-4.7-flash")
        self.assertFalse(p["forced_tools"])          # Z.ai accepts only tool_choice="auto"

    def test_zai_coding_plan_base_and_reasoning(self):
        p = llm.provider({"ZAI_API_KEY": "k", "ZAI_BASE_URL": "https://api.z.ai/api/coding/paas/v4/",
                          "ZAI_MODEL": "glm-5.3"})
        self.assertEqual(p["base"], "https://api.z.ai/api/coding/paas/v4")
        self.assertEqual(p["extra"], {"reasoning_effort": "low"})

    def test_order_and_explicit_choice(self):
        env = {"ZAI_API_KEY": "z", "UPSTAGE_API_KEY": "u"}
        self.assertEqual(llm.provider(env)["name"], "glm")
        self.assertEqual(llm.provider({**env, "LLM_PROVIDER": "solar"})["name"], "solar")
        self.assertIsNone(llm.provider({"UPSTAGE_API_KEY": "u", "LLM_PROVIDER": "zai"}))
        # LLM_* only counts when all three are set
        self.assertEqual(llm.provider({**env, "LLM_API_KEY": "x", "LLM_MODEL": "m"})["name"], "glm")
        full = {**env, "LLM_API_KEY": "x", "LLM_MODEL": "m", "LLM_BASE_URL": "https://e.example/v1"}
        self.assertEqual(llm.provider(full)["name"], "llm")

    def test_public_hides_key(self):
        pub = llm.public(llm.provider({"ZAI_API_KEY": "secret-key"}))
        self.assertNotIn("secret-key", json.dumps(pub))
        self.assertEqual(pub["host"], "api.z.ai")

    def test_payload_tool_choice_and_json_mode(self):
        glm = llm.provider({"ZAI_API_KEY": "k"})
        solar = llm.provider({"UPSTAGE_API_KEY": "k"})
        msgs = [{"role": "user", "content": "hi"}]
        self.assertEqual(llm.payload(glm, msgs, tools=[{}], tool_choice="required")["tool_choice"], "auto")
        self.assertEqual(llm.payload(solar, msgs, tools=[{}], tool_choice="required")["tool_choice"], "required")
        self.assertEqual(llm.payload(glm, msgs, json_mode=True)["response_format"], {"type": "json_object"})
        self.assertNotIn("response_format", llm.payload(solar, msgs, json_mode=True))
        self.assertNotIn("tools", llm.payload(glm, msgs))

    def test_tool_args_string_or_object(self):
        self.assertEqual(llm.tool_args({"function": {"arguments": '{"k": 3}'}}), {"k": 3})
        self.assertEqual(llm.tool_args({"function": {"arguments": {"k": 3}}}), {"k": 3})
        self.assertEqual(llm.tool_args({"function": {"arguments": "not json"}}), {})
        self.assertEqual(llm.tool_args({"function": {}}), {})

    def test_parse_json_object(self):
        self.assertEqual(llm.parse_json_object('{"a": 1}'), {"a": 1})
        self.assertEqual(llm.parse_json_object('```json\n{"a": [1]}\n```'), {"a": [1]})
        with self.assertRaises(ValueError):
            llm.parse_json_object("no json here")


def _engine() -> TrendEngine:
    heads = ["Scalia Dies At 79", "Senate Fights Over Scalia Seat", "Obama Weighs Scalia Replacement",
             "Weather Turns Cold", "Scalia Funeral Draws Crowds"] * 3
    arts = [Article(i, "2016-02-%02d" % (10 + i // 5), h, "", "POLITICS", f"https://x/{i}",
                    tuple(tokenize(h)), tuple(phrases(h))) for i, h in enumerate(heads)]
    eng = TrendEngine(arts, EngineConfig(k=5))
    eng.reset(start_date="2016-02-10")
    eng.step(len(arts))
    return eng


class GlmAgentTest(unittest.TestCase):
    def setUp(self):
        self.engine = _engine()

    def test_glm_seeds_tools_and_never_sends_required(self):
        sent = []

        def fake_post(url, key, payload, timeout=60):
            sent.append(payload)
            self.assertTrue(url.startswith("https://api.z.ai/api/paas/v4/chat/completions"))
            self.assertNotEqual(payload.get("tool_choice"), "required")
            # the app already ran search_related_news; cite one of the returned ids
            tool_msgs = [m for m in payload["messages"] if m["role"] == "tool"]
            arts = json.loads(tool_msgs[-1]["content"])["articles"]
            return {"choices": [{"message": {"content": f"scalia 관련 기사 [#{arts[0]['id']}]"}}]}

        with mock.patch.dict(os.environ, {"ZAI_API_KEY": "test", "UPSTAGE_API_KEY": ""}), \
                mock.patch.object(agent, "_post", fake_post):
            res = agent.ask(self.engine, "scalia 왜 화제야?")
        self.assertEqual(res["mode"], "glm (glm-4.7-flash)")
        self.assertTrue(res["verified"])
        self.assertEqual(len(sent), 1)
        seeded = [t["tool"] for t in res["trace"]]
        self.assertEqual(seeded, ["get_keyword_stats", "search_related_news"])
        self.assertEqual(res["provider"]["label"], "GLM")

    def test_glm_object_arguments_are_echoed_as_string(self):
        calls = {"n": 0}

        def fake_post(url, key, payload, timeout=60):
            calls["n"] += 1
            if calls["n"] == 1:      # model asks for one more tool, arguments as an object
                return {"choices": [{"message": {"content": None, "tool_calls": [
                    {"id": "c1", "type": "function",
                     "function": {"name": "get_top_keywords", "arguments": {"k": 3}}}]}}]}
            assistant = [m for m in payload["messages"] if m["role"] == "assistant" and m.get("tool_calls")]
            self.assertIsInstance(assistant[-1]["tool_calls"][0]["function"]["arguments"], str)
            tool_msgs = [m for m in payload["messages"] if m["role"] == "tool" and m["tool_call_id"] == "seed_1"]
            first = json.loads(tool_msgs[0]["content"])["articles"][0]["id"]
            return {"choices": [{"message": {"content": f"답 [#{first}]"}}]}

        with mock.patch.dict(os.environ, {"ZAI_API_KEY": "test"}), mock.patch.object(agent, "_post", fake_post):
            res = agent.ask(self.engine, "scalia 왜 화제야?")
        self.assertTrue(res["verified"])
        self.assertEqual(res["trace"][-1], {"tool": "get_top_keywords", "args": {"k": 3},
                                            "summary": res["trace"][-1]["summary"]})

    def test_glm_failure_falls_back_with_glm_label(self):
        def boom(url, key, payload, timeout=60):
            raise TimeoutError("slow")

        with mock.patch.dict(os.environ, {"ZAI_API_KEY": "test"}), mock.patch.object(agent, "_post", boom):
            res = agent.ask(self.engine, "scalia 왜 화제야?")
        self.assertEqual(res["mode"], "offline-fallback")
        self.assertIn("GLM", res["warning"])


if __name__ == "__main__":
    unittest.main()
