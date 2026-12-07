"""Cross-dashboard provider integration and evidence checks, without network calls."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import anthropic
import httpx2

from trendpulse import gkg_agent as A, gkg_llm as M, llm
from trendpulse.gkg_live_snapshot import LiveReader, demo_snapshot

NOW = 1796126400
CLAUDE = {"ANTHROPIC_API_KEY": "secret-placeholder", "LLM_PROVIDER": "claude"}
SOLAR = {"UPSTAGE_API_KEY": "solar-placeholder"}


def text(value):
    return SimpleNamespace(type="text", text=value)


def message(*blocks, stop="end_turn"):
    return SimpleNamespace(content=list(blocks), stop_reason=stop, stop_details=None,
                           usage=SimpleNamespace(input_tokens=12, output_tokens=9))


class FakeClaude:
    def __init__(self, replies):
        self.replies, self.calls, self.options = list(replies), [], []
        self.messages = SimpleNamespace(create=self.create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        result = self.replies.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def with_options(self, **kwargs):
        self.options.append(kwargs)
        return self


class GkgProviderTest(unittest.TestCase):
    def setUp(self):
        self.reader = LiveReader(demo_snapshot(NOW))
        self.key = self.reader.snap["tabs"]["major"]["rows"]["all"][0]["key"]
        self.idx = self.reader.evidence(self.key)["articles"][0]["idx"]

    def test_selection_matches_shared_module_and_public_info_excludes_secrets(self):
        cases = [CLAUDE, {"ZAI_API_KEY": "glm-placeholder"}, SOLAR,
                 {**CLAUDE, "ZAI_API_KEY": "glm-placeholder", "LLM_PROVIDER": ""},
                 {"LLM_API_KEY": "x", "LLM_MODEL": "m", "LLM_BASE_URL": "https://example.test/v1"}]
        for env in cases:
            with self.subTest(env=list(env)), mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(A.provider()["name"], llm.provider()["name"])
                self.assertEqual(M.llm_config()["api"], llm.provider()["api"])
                self.assertNotIn("key", A.public_provider())
                self.assertNotIn("placeholder", json.dumps(A.public_provider()))

    def test_claude_seeded_evidence_and_native_tool_round_trip(self):
        thinking = SimpleNamespace(type="thinking", thinking="private", signature="signed")
        first = message(thinking, SimpleNamespace(type="tool_use", id="tool1", name="get_top",
                                                 input={"tab": "major", "k": 2}), stop="tool_use")
        client = FakeClaude([first, message(text(f"근거 요약 [#{self.idx}]"))])
        with mock.patch.dict(os.environ, CLAUDE, clear=True), mock.patch.object(llm, "_claude_client", return_value=client):
            result = A.ask(self.reader, "왜 늘었어?", key=self.key)
        self.assertTrue(result["verified"])
        self.assertTrue(result["mode"].startswith("claude"))
        self.assertEqual(result["trace"][0]["tool"], "get_key_detail")
        self.assertTrue(result["trace"][0]["seeded"])
        sent = client.calls[0]["messages"]
        self.assertEqual(len(sent), 1)
        self.assertIn("get_key_detail", sent[0]["content"])
        self.assertIn(self.reader.evidence(self.key)["articles"][0]["title"], sent[0]["content"])
        self.assertEqual(client.calls[1]["messages"][1]["content"], first.content)
        self.assertEqual(client.calls[1]["messages"][2]["content"][0]["tool_use_id"], "tool1")
        self.assertTrue(all(option["max_retries"] == 0 for option in client.options))

    def test_glm_uses_seeded_data_and_auto_tools(self):
        calls = []

        def post(url, key, body):
            calls.append(body)
            return {"choices": [{"message": {"content": f"요약 [#{self.idx}]"}}]}

        with mock.patch.dict(os.environ, {"ZAI_API_KEY": "glm-placeholder"}, clear=True), mock.patch.object(A, "_post", post):
            result = A.ask(self.reader, "why?", key=self.key)
        self.assertTrue(result["mode"].startswith("glm"))
        self.assertEqual(calls[0]["tool_choice"], "auto")
        self.assertIn("get_key_detail", calls[0]["messages"][1]["content"])

    def test_frozen_flag_never_selects_or_calls_configured_provider(self):
        with mock.patch.dict(os.environ, CLAUDE, clear=True), mock.patch.object(llm, "chat") as chat:
            result = A.ask(self.reader, "why?", key=self.key, offline=True)
            self.assertEqual(A.public_provider(offline=True)["name"], "offline")
        chat.assert_not_called()
        self.assertEqual(result["mode"], "offline")

    def test_missing_claude_sdk_falls_back_without_breaking_request(self):
        with mock.patch.dict(os.environ, CLAUDE, clear=True), \
                mock.patch.object(llm, "_claude_client", side_effect=ImportError("anthropic missing")):
            result = A.ask(self.reader, "why?", key=self.key)
        self.assertEqual(result["mode"], "offline-fallback")
        self.assertIn("anthropic", result["warning"])

    def test_provider_cannot_claim_verification_without_successful_tools(self):
        def post(url, key, body):
            return {"choices": [{"message": {"content": "도구를 쓰지 않은 답변"}}]}

        with mock.patch.dict(os.environ, SOLAR, clear=True), mock.patch.object(A, "_post", post):
            result = A.ask(self.reader, "현재 이슈?")
        self.assertEqual(result["mode"], "offline-fallback")

    def test_valid_citation_for_another_entity_does_not_replace_requested_lookup(self):
        other = next(row["key"] for row in self.reader.snap["tabs"]["major"]["rows"]["all"]
                     if row["key"] != self.key)
        other_idx = self.reader.evidence(other)["articles"][0]["idx"]
        answers = iter([
            {"tool_calls": [{"id": "other", "function": {"name": "get_key_detail",
                                                              "arguments": json.dumps({"key": other})}}]},
            {"content": f"다른 사건의 기사 [#{other_idx}]"},
            {"content": f"다른 사건의 기사 [#{other_idx}]"},
        ])

        def post(url, key, body):
            return {"choices": [{"message": next(answers)}]}

        with mock.patch.dict(os.environ, SOLAR, clear=True), mock.patch.object(A, "_post", post):
            result = A.ask(self.reader, "why?", key=self.key)
        self.assertEqual(result["mode"], "offline-fallback")

    def test_tool_arguments_and_excessive_requests_are_bounded(self):
        tools = A.GkgTools(self.reader, None)
        self.assertIn("error", tools.call("get_top", []))
        self.assertIn("error", tools.call("get_top", {"k": float("inf")}))
        calls = [{"id": f"t{i}", "name": "get_key_detail", "args": {"key": self.key}} for i in range(20)]
        turns = []

        def reply(prov, system, messages, **kwargs):
            turns.append(list(messages))
            if len(turns) == 1:
                return {"text": "", "tool_calls": calls, "assistant": {"role": "assistant", "content": "", "tool_calls": calls}}
            return {"text": f"요약 [#{self.idx}]", "tool_calls": [], "assistant": {"role": "assistant", "content": "done"}}

        original = A.GkgTools.call
        with mock.patch.dict(os.environ, SOLAR, clear=True), mock.patch.object(llm, "chat", side_effect=reply), \
                mock.patch.object(A.GkgTools, "call", autospec=True, side_effect=original) as dispatch:
            result = A.ask(self.reader, "why?", key=self.key)
        self.assertTrue(result["verified"])
        self.assertEqual(dispatch.call_count, A.MAX_CALLS_PER_ROUND)
        self.assertEqual(len([turn for turn in turns[1] if turn["role"] == "tool"]), len(calls))

    def test_expired_budget_prevents_new_model_call(self):
        with mock.patch.dict(os.environ, SOLAR, clear=True), mock.patch.object(A.time, "monotonic", side_effect=[0, 151]), \
                mock.patch.object(llm, "chat") as chat:
            result = A.ask(self.reader, "current issues?")
        chat.assert_not_called()
        self.assertEqual(result["mode"], "offline-fallback")


class CardProviderTest(unittest.TestCase):
    def test_claude_retry_uses_remaining_budget_and_disables_nested_retries(self):
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        rate = anthropic.RateLimitError("limited", response=httpx2.Response(429, request=request), body=None)
        client = FakeClaude([rate, message(text('{"terms": ["폴란드 총격 사건"]}'))])
        clock = [0.0]
        with mock.patch.object(llm, "_claude_client", return_value=client):
            card = M.SolarClient(A.provider(CLAUDE), None, "terms", clock=lambda: clock[0],
                                 sleep=lambda n: clock.__setitem__(0, clock[0] + n), budget_seconds=5)
            result = card.chat("event", [{"role": "user", "content": "terms"}])
        self.assertEqual(result["status"], "ok")
        self.assertEqual([options["timeout"] for options in client.options], [5, 3])
        self.assertTrue(all(options["max_retries"] == 0 for options in client.options))
        self.assertEqual(len(client.calls), 2)

    def test_retry_is_not_started_when_delay_would_use_remaining_budget(self):
        client = FakeClaude([])
        with mock.patch.object(llm, "_claude_client", return_value=client), \
                mock.patch.object(llm, "chat", side_effect=llm.LLMError("limited", 429)) as chat:
            card = M.SolarClient(A.provider(CLAUDE), None, "terms", clock=lambda: 0, budget_seconds=1,
                                 sleep=lambda _: self.fail("retry slept beyond budget"))
            self.assertEqual(card.chat("event", [{"role": "user", "content": "terms"}])["status"], "error")
        self.assertEqual(chat.call_count, 1)

    def test_summary_rewrite_preserves_claude_native_turn_without_logging_thinking(self):
        first = message(SimpleNamespace(type="thinking", thinking="never-log-this", signature="s"), text(json.dumps(
            {"title": "키 설명", "summary": ["첫 줄 [1]", "둘째 줄 [2]"]}, ensure_ascii=False)))
        second = message(text(json.dumps({"title": "사건 설명", "summary": ["첫 줄 [1]", "둘째 줄 [2]"]}, ensure_ascii=False)))
        client = FakeClaude([first, second])
        sources = [{"n": i, "title": f"headline {i}", "domain": "example.test", "url": f"https://example.test/{i}",
                    "utc": M.now_iso(NOW)} for i in (1, 2)]
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(llm, "_claude_client", return_value=client):
            log = os.path.join(folder, "log.jsonl")
            generator = M.SolarClient(A.provider(CLAUDE), log, "summary", clock=lambda: 0)
            card = M.CardLlm(folder, generator, generator, sleep=lambda _: None)
            result = card.card_summary(["P:test person"], NOW, sources)
            with open(log, encoding="utf-8") as stream:
                logged = stream.read()
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["rewritten"])
        self.assertEqual(client.calls[1]["messages"][1]["content"], first.content)
        self.assertNotIn("never-log-this", logged)
        self.assertNotIn("secret-placeholder", logged)


if __name__ == "__main__":
    unittest.main()
