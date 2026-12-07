"""Claude provider through llm.chat: request shape, tool round trip, errors. No network (fake client)."""
from __future__ import annotations

import json
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

import anthropic
import httpx2

from trendpulse import agent, llm
from trendpulse.features.alerts import core as alerts_core
from trendpulse.features.site_keywords import core as site_core
from tests.test_llm import _engine

CLAUDE_ENV = {"ANTHROPIC_API_KEY": "test-key", "ZAI_API_KEY": "", "UPSTAGE_API_KEY": "", "LLM_API_KEY": "",
              "LLM_PROVIDER": "", "ANTHROPIC_MODEL": "", "ANTHROPIC_EFFORT": ""}


def text(t):
    return SimpleNamespace(type="text", text=t)


def tool_use(cid, name, args):
    return SimpleNamespace(type="tool_use", id=cid, name=name, input=args)


def message(*blocks, stop="end_turn"):
    return SimpleNamespace(content=list(blocks), stop_reason=stop, stop_details=None,
                           usage=SimpleNamespace(input_tokens=11, output_tokens=7))


class FakeClient:
    """Records every create() call; replies come from a list or a function of the request."""

    def __init__(self, replies):
        self.replies, self.calls = replies, []
        self.messages = SimpleNamespace(create=lambda **kw: self._create("plain", kw))
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: self._create("beta", kw)))

    def _create(self, endpoint, kw):
        self.calls.append((endpoint, kw))
        r = self.replies(kw) if callable(self.replies) else self.replies[len(self.calls) - 1]
        if isinstance(r, Exception):
            raise r
        return r


def claude(**env):
    with mock.patch.dict(os.environ, {**CLAUDE_ENV, **env}):
        return llm.provider()


class ProviderTest(unittest.TestCase):
    def test_selection_order_and_defaults(self):
        p = claude()
        self.assertEqual((p["name"], p["api"], p["model"], p["forced_tools"]), ("claude", "anthropic", "claude-opus-5-5", False))
        self.assertEqual(llm.public(p), {"enabled": True, "name": "claude", "label": "Claude",
                                         "model": "claude-opus-5-5", "host": "api.anthropic.com"})
        self.assertEqual(claude(ZAI_API_KEY="z")["name"], "glm")                     # GLM keeps priority
        self.assertEqual(claude(ZAI_API_KEY="z", LLM_PROVIDER="claude")["name"], "claude")
        self.assertEqual(claude(ANTHROPIC_MODEL="claude-haiku-5-5")["model"], "claude-haiku-5-5")


class ChatShapeTest(unittest.TestCase):
    TOOLS = [{"type": "function", "function": {"name": "get_top_keywords", "description": "top",
                                               "parameters": {"type": "object", "properties": {"k": {"type": "integer"}}}}}]

    def test_request_shape(self):
        fake = FakeClient([message(text("pong"))])
        res = llm.chat(claude(), "SYS", [{"role": "user", "content": "hi"}], tools=self.TOOLS,
                       force_tool=True, temperature=0.7, effort="low", client=fake)
        endpoint, kw = fake.calls[0]
        self.assertEqual(endpoint, "beta")                                        # opus-5-5: refusal fallbacks on
        self.assertEqual((kw["betas"], kw["fallbacks"]), ([llm.FALLBACK_BETA], "default"))
        self.assertEqual(kw["system"], "SYS")
        self.assertEqual(kw["output_config"], {"effort": "low"})
        self.assertNotIn("temperature", kw)                                       # 400 on Opus 5.5
        self.assertNotIn("tool_choice", kw)                                       # forced choice 400s too
        self.assertEqual(kw["tools"][0]["input_schema"]["properties"], {"k": {"type": "integer"}})
        self.assertEqual(kw["messages"], [{"role": "user", "content": "hi"}])
        self.assertEqual((res["text"], res["tool_calls"], res["usage"]), ("pong", [], {"input": 11, "output": 7}))

    def test_model_without_fallbacks_uses_plain_endpoint_and_env_effort_wins(self):
        fake = FakeClient([message(text("{\"a\": 1}"))])
        llm.chat(claude(ANTHROPIC_MODEL="claude-haiku-5-5", ANTHROPIC_EFFORT="high"), "S",
                 [{"role": "user", "content": "x"}], json_mode=True, effort="low", client=fake)
        endpoint, kw = fake.calls[0]
        self.assertEqual(endpoint, "plain")
        self.assertNotIn("fallbacks", kw)
        self.assertEqual(kw["output_config"], {"effort": "high"})
        self.assertTrue(kw["system"].endswith("Reply with one JSON object and nothing else."))

    def test_tool_round_trip_passes_content_back_unchanged(self):
        first = message(SimpleNamespace(type="thinking", thinking="", signature="sig"),
                        tool_use("tu1", "get_top_keywords", {"k": 3}), tool_use("tu2", "get_top_keywords", {"k": 5}),
                        stop="tool_use")
        fake = FakeClient([first, message(text("done"))])
        prov, turns = claude(), [{"role": "user", "content": "q"}]
        r1 = llm.chat(prov, "S", turns, tools=self.TOOLS, client=fake)
        self.assertEqual([c["id"] for c in r1["tool_calls"]], ["tu1", "tu2"])
        turns += [r1["assistant"], {"role": "tool", "id": "tu1", "content": "A"}, {"role": "tool", "id": "tu2", "content": "B"}]
        llm.chat(prov, "S", turns, tools=self.TOOLS, client=fake)
        sent = fake.calls[1][1]["messages"]
        self.assertEqual(len(sent), 3)
        self.assertEqual(sent[1]["role"], "assistant")
        self.assertEqual(sent[1]["content"], first.content)                       # thinking block included, as received
        self.assertEqual(sent[2], {"role": "user", "content": [                    # both results in one user message
            {"type": "tool_result", "tool_use_id": "tu1", "content": "A"},
            {"type": "tool_result", "tool_use_id": "tu2", "content": "B"}]})

    def test_errors_become_llm_error_with_status(self):
        req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        auth = anthropic.AuthenticationError("invalid x-api-key", response=httpx2.Response(401, request=req), body=None)
        cases = [(auth, 401), (anthropic.APIConnectionError(request=req), None),
                 (message(text("x"), stop="refusal"), None), (message(text("cut"), stop="max_tokens"), None)]
        for reply, status in cases:
            with self.subTest(reply=type(reply).__name__):
                with self.assertRaises(llm.LLMError) as ctx:
                    llm.chat(claude(), "S", [{"role": "user", "content": "x"}], client=FakeClient([reply]))
                self.assertEqual(ctx.exception.status, status)


class ClaudeAgentTest(unittest.TestCase):
    def setUp(self):
        self.engine = _engine()

    def test_seeds_as_data_then_tool_loop_then_verified_answer(self):
        def replies(kw):
            msgs = kw["messages"]
            if len(msgs) == 1:                     # first call: the seeded results are in the question
                self.assertIn("search_related_news", msgs[0]["content"])
                return message(tool_use("tu1", "get_top_keywords", {"k": 3}), stop="tool_use")
            self.assertEqual(msgs[1]["content"][0].type, "tool_use")             # model's own turn, unchanged
            self.assertEqual(msgs[2]["content"][0]["tool_use_id"], "tu1")
            seeded = msgs[0]["content"].split("[search_related_news", 1)[1]
            first_id = re.search(r'"id": (\d+)', seeded).group(1)
            return message(text(f"scalia 관련 보도가 늘었다 [#{first_id}]"))

        fake = FakeClient(replies)
        with mock.patch.dict(os.environ, CLAUDE_ENV), mock.patch.object(llm, "_claude_client", lambda prov: fake):
            res = agent.ask(self.engine, "scalia 왜 화제야?")
        self.assertTrue(res["verified"], res.get("warning"))
        self.assertEqual(res["mode"], "claude (claude-opus-5-5)")
        self.assertEqual([t["tool"] for t in res["trace"]], ["get_keyword_stats", "search_related_news", "get_top_keywords"])
        self.assertEqual(len(fake.calls), 2)
        self.assertNotIn("tool_choice", fake.calls[0][1])
        self.assertEqual(fake.calls[0][1]["output_config"], {"effort": "medium"})

    def test_refusal_falls_back_to_offline_with_claude_label(self):
        fake = FakeClient([message(text(""), stop="refusal")])
        with mock.patch.dict(os.environ, CLAUDE_ENV), mock.patch.object(llm, "_claude_client", lambda prov: fake):
            res = agent.ask(self.engine, "scalia 왜 화제야?")
        self.assertEqual(res["mode"], "offline-fallback")
        self.assertIn("Claude", res["warning"])
        self.assertIn("거절", res["warning"])


class ClaudeJsonCallersTest(unittest.TestCase):
    def test_alert_sentence_parsed_by_claude(self):
        rule = {"trigger": "top_entry", "keywords": ["scalia"], "top": 10, "first_only": True}
        fake = FakeClient([message(text("```json\n" + json.dumps(rule) + "\n```"))])
        with mock.patch.object(llm, "_claude_client", lambda prov: fake):
            res = alerts_core.parse("스칼리아가 Top 10에 처음 들어오면", 20, prov=claude())
        self.assertEqual((res["parser"], res["rule"]["keywords"], res["rule"]["top"]), ("claude", ["scalia"], 10))
        self.assertEqual(fake.calls[0][1]["output_config"], {"effort": "low"})

    def test_alert_parse_falls_back_on_claude_error(self):
        fake = FakeClient([message(text(""), stop="refusal")])
        with mock.patch.object(llm, "_claude_client", lambda prov: fake):
            res = alerts_core.parse("scalia가 top 5에 들면", 20, prov=claude())
        self.assertEqual(res["parser"], "offline")
        self.assertTrue(any("Claude 해석 실패" in w for w in res["warnings"]))

    def test_site_keywords_kept_only_when_in_headlines(self):
        items = [{"id": 1, "title": "Storm hits coast"}, {"id": 2, "title": "Storm warning extended"}]
        reply = {"keywords": [{"keyword": "storm", "evidence": [1, 2], "note": "폭풍"},
                              {"keyword": "earthquake", "evidence": [1]}]}
        fake = FakeClient([message(text(json.dumps(reply)))])
        with mock.patch.object(llm, "_claude_client", lambda prov: fake):
            res = site_core.llm_keywords(items, claude(), k=5)
        self.assertEqual([k["keyword"] for k in res["keywords"]], ["storm"])
        self.assertEqual(res["dropped"][0]["keyword"], "earthquake")
        self.assertEqual(res["provider"]["label"], "Claude")


if __name__ == "__main__":
    unittest.main()
