"""Step 14: Solar Korean search terms and card summaries with fake LLM answers (no network)."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from trendpulse import gkg_cards as C, gkg_l3h as L, gkg_llm as M, gkg_recheck as R  # noqa: E402
from tests.test_gkg_recheck import NOW, S, H, D, FakeWeb, rss  # noqa: E402

SECRET = "up_TESTKEY_never_written_0123456789"
CFG = {"key": SECRET, "base": "https://api.example.test/v1", "model": "solar-test"}
TITLES = [(S + 60 * i, f"https://x.test/{i}", [], [], f"site{i}.com", t) for i, t in enumerate(
    ["Gunman kills 3 in Krakow mall", "Krakow mall shooting: suspect held", "gunman kills 3 in krakow mall",
     "Poland mourns Krakow victims", "Krakow shooting suspect charged", "Polish PM visits Krakow", "extra"])]


def answer(content):
    return {"choices": [{"message": {"content": content}}], "model": "solar-test"}


class FakePost:
    """Returns the queued answers in order; an Exception in the queue is raised. Records every call."""

    def __init__(self, *queue):
        self.queue, self.calls = list(queue), []

    def __call__(self, url, key, payload, timeout=None):
        self.calls.append({"url": url, "key": key, "payload": payload, "timeout": timeout})
        x = self.queue.pop(0)
        if isinstance(x, Exception):
            raise x
        return answer(x) if isinstance(x, str) else x


class LlmTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.log = os.path.join(self.dir, "llm_log.jsonl")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def llm(self, post, **kw):
        mk = lambda p: M.SolarClient(CFG, self.log, p, post=post, clock=lambda: 0.0, **kw)  # noqa: E731
        return M.CardLlm(self.dir, mk("korean_terms"), mk("card_summary"), sleep=lambda s: None)

    def log_rows(self):
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(x) for x in f]

    def sources(self, n=5):
        return M.representative_articles(TITLES, n)

    # ------------------------------------------------------------------ config
    def test_config_and_leftover_vars(self):
        self.assertIsNone(M.solar_config({}))
        c = M.solar_config({"UPSTAGE_API_KEY": " k ", "UPSTAGE_MODEL": "solar-mini"})
        self.assertEqual((c["key"], c["model"], c["base"]), ("k", "solar-mini", "https://api.upstage.ai/v1"))
        self.assertEqual(M.solar_config({"UPSTAGE_API_KEY": "k"})["model"], "solar-pro2")
        self.assertEqual(M.leftover_llm_vars({"LLM_BASE_URL": "x", "LLM_MODEL": "", "UPSTAGE_API_KEY": "k"}),
                         ["LLM_BASE_URL"])

    def test_representative_titles_dedupe_and_number(self):
        s = self.sources()
        self.assertEqual([x["n"] for x in s], [1, 2, 3, 4, 5])
        self.assertNotIn("gunman kills 3 in krakow mall", [x["title"] for x in s])     # same title, other case
        self.assertEqual(s[2]["title"], "Poland mourns Krakow victims")

    # ------------------------------------------------------------------ terms
    def test_terms_normal_cached_and_logged(self):
        post = FakePost('```json\n{"terms": ["폴란드 크라쿠프 총기난사", "크라쿠프 쇼핑몰 총격", "Krakow"]}\n```')
        llm = self.llm(post)
        r = llm.korean_terms(["L:krakow, poland"], S, self.sources())
        self.assertEqual((r["status"], r["terms"], r["cached"]), ("ok", ["폴란드 크라쿠프 총기난사", "크라쿠프 쇼핑몰 총격"], False))
        self.assertEqual(post.calls[0]["timeout"], 20.0)
        self.assertEqual(post.calls[0]["payload"]["model"], "solar-test")
        self.assertIn("[1] Gunman kills 3 in Krakow mall", post.calls[0]["payload"]["messages"][1]["content"])
        again = self.llm(FakePost()).korean_terms(["L:krakow, poland"], S, self.sources())   # new run, same cache
        self.assertEqual((again["terms"], again["cached"]), (r["terms"], True))
        row = self.log_rows()[0]
        self.assertEqual((row["purpose"], row["status"], row["model"], row["event"]),
                         ("korean_terms", "ok", "solar-test", f"L:krakow, poland|{S}"))
        self.assertIn("총기난사", row["response"])
        self.assertIn("utc", row)
        self.assertEqual(row["messages"][0]["role"], "system")

    def test_terms_broken_json_is_invalid_and_cached(self):
        llm = self.llm(FakePost("검색어: 크라쿠프 총기난사"))
        r = llm.korean_terms(["L:krakow"], S, self.sources())
        self.assertEqual(r["status"], "invalid")
        self.assertEqual(self.llm(FakePost()).korean_terms(["L:krakow"], S, self.sources())["status"], "invalid")
        for bad in ('{"terms": "not korean"}', '{"terms": [1, 2]}', '["크라쿠프"]', '{"other": 1}'):
            with self.assertRaises(ValueError):
                M.parse_terms(bad)

    def test_terms_timeout_not_cached_then_retried(self):
        llm = self.llm(FakePost(TimeoutError("timed out")))
        r = llm.korean_terms(["L:krakow"], S, self.sources())
        self.assertEqual((r["status"], r["cached"]), ("error", False))
        self.assertIn("TimeoutError", r["error"])
        self.assertIsNone(llm.cached_terms(["L:krakow"], S))
        r2 = self.llm(FakePost('{"terms": ["크라쿠프 총격"]}')).korean_terms(["L:krakow"], S, self.sources())
        self.assertEqual(r2["terms"], ["크라쿠프 총격"])
        self.assertEqual(self.log_rows()[0]["status"], "error")

    def test_limits_and_failures_in_row(self):
        post = FakePost(*[TimeoutError("t")] * 5)
        c = M.SolarClient(CFG, self.log, "x", post=post, clock=lambda: 0.0)
        for _ in range(5):
            c.chat("e", [])
        self.assertEqual((len(post.calls), c.stop_reason()), (3, "3 failures in a row"))
        c2 = M.SolarClient(CFG, None, "x", post=FakePost("a", "b", "c"), clock=lambda: 0.0, max_calls=2)
        self.assertEqual([c2.chat("e", [])["status"] for _ in range(3)], ["ok", "ok", "skipped"])
        t = [0.0]
        c3 = M.SolarClient(CFG, None, "x", post=FakePost("a", "b"), clock=lambda: t[0], budget_seconds=10)
        self.assertEqual(c3.chat("e", [])["status"], "ok")
        t[0] = 11.0
        self.assertEqual(c3.chat("e", [])["status"], "skipped")

    def test_key_never_written(self):
        import urllib.error
        err = urllib.error.URLError(f"bad header Bearer {SECRET}")
        llm = self.llm(FakePost(err, f'{{"terms": ["{SECRET}"]}}', '{"title": "t", "summary": ["a [1]", "b [2]"]}'))
        llm.korean_terms(["P:a"], S, self.sources())
        llm.korean_terms(["P:b"], S, self.sources())
        llm.card_summary(["P:c"], S, self.sources())
        for name in os.listdir(self.dir):
            with open(os.path.join(self.dir, name), encoding="utf-8") as f:
                self.assertNotIn(SECRET, f.read(), name)
        self.assertNotIn("key", self.log_rows()[0])

    # ------------------------------------------------------------------ summaries
    def test_summary_normal(self):
        txt = json.dumps({"title": "폴란드 크라쿠프 쇼핑몰 총격으로 3명 사망",
                          "summary": ["크라쿠프 쇼핑몰에서 총격으로 3명이 숨졌다 [1]", "용의자가 붙잡혀 기소됐다 [2][4]"]},
                         ensure_ascii=False)
        r = self.llm(FakePost(txt)).card_summary(["L:krakow"], S, self.sources())
        self.assertEqual((r["status"], r["cited"]), ("ok", [1, 2, 4]))
        self.assertEqual(len(r["lines"]), 2)

    def test_summary_missing_citation_number_falls_back_to_offline(self):
        txt = json.dumps({"title": "제목", "summary": ["첫 줄 [1]", "둘째 줄 [7]"]}, ensure_ascii=False)
        llm = self.llm(FakePost(txt))
        card = {"keys": ["L:krakow"], "surge_time": S, "sources": self.sources()}
        self.assertIsNone(C.llm_summary(card, llm))
        self.assertEqual(card["summary_llm_status"]["status"], "rejected")
        self.assertIn("[7]", card["summary_llm_status"]["error"])
        for bad in ('{"title": "t", "summary": ["a [1]"]}', '{"title": "t", "summary": ["a [1]", "b"]}',
                    '{"title": "", "summary": ["a [1]", "b [1]"]}', 'not json', '{"title": "t", "summary": ["a [0]", "b [1]"]}'):
            with self.assertRaises(ValueError, msg=bad):
                M.parse_summary(bad, 5)

    def test_summary_broken_json_and_timeout(self):
        card = {"keys": ["L:k"], "surge_time": S, "sources": self.sources()}
        self.assertIsNone(C.llm_summary(card, self.llm(FakePost('{"title": "t", "summary": ['))))
        self.assertEqual(card["summary_llm_status"]["status"], "rejected")
        card2 = {"keys": ["L:k2"], "surge_time": S, "sources": self.sources()}
        self.assertIsNone(C.llm_summary(card2, self.llm(FakePost(TimeoutError("timed out")))))
        self.assertEqual(card2["summary_llm_status"]["status"], "error")
        self.assertIsNone(C.llm_summary(card2, None))

    def test_summary_ok_gives_label(self):
        txt = '{"title": "크라쿠프 총격", "summary": ["3명 사망 [1]", "용의자 체포 [2]"]}'
        card = {"keys": ["L:k"], "surge_time": S, "sources": self.sources()}
        x = C.llm_summary(card, self.llm(FakePost(txt)))
        self.assertEqual((x["label"], x["provider"], x["title"]), ("LLM 요약(Solar)", "Solar", "크라쿠프 총격"))


    # ------------------------------------------------------------------ prompt v2 (2026-12-01)
    def test_terms_v2_event_centred_prompt_and_latin_terms_dropped(self):
        post = FakePost('{"terms": ["Krakow 총기난사", "보도 소식", "폴란드 크라쿠프 총기난사", "크라쿠프 쇼핑몰 총격"]}')
        r = self.llm(post).korean_terms(["L:krakow, poland"], S, self.sources())
        self.assertEqual(r["terms"], ["폴란드 크라쿠프 총기난사", "크라쿠프 쇼핑몰 총격"])
        system, user = (m["content"] for m in post.calls[0]["payload"]["messages"])
        self.assertIn("사건 자체", system)
        self.assertIn("미국 전역 항공 운항 중단", system)
        self.assertIn("영어 단어", system)
        self.assertTrue(user.startswith("관련 이름: L:krakow, poland"))
        with self.assertRaises(ValueError):
            M.parse_terms('{"terms": ["Krakow 총격", "Nato 정상회의"]}')

    def test_versions_bumped_old_cache_ignored(self):
        self.assertEqual((M.TERMS_VERSION, M.SUMMARY_VERSION), ("terms-3", "summary-2"))
        store = M.JsonStore(os.path.join(self.dir, "llm_terms.json"))
        store.set(f"terms-2|{M.event_ident(['L:k'], S)}", {"status": "ok", "terms": ["옛 검색어"]})
        self.assertIsNone(self.llm(FakePost()).cached_terms(["L:k"], S))
        r = self.llm(FakePost('{"terms": ["새 검색어"]}')).korean_terms(["L:k"], S, self.sources())
        self.assertEqual((r["terms"], r["cached"]), (["새 검색어"], False))

    def test_terms3_acronyms_allowed_one_word_and_generic_dropped(self):
        ok = ["트럼프 BBC 명예훼손 소송", "FBI 범죄정보 해킹 수사", "NASA 달 탐사 연기", "GTA 6 출시 연기"]
        for t in ok:
            self.assertTrue(M.term_ok(t), t)
        bad = ["티케팅", "테디", "브루노마스", "공연 티케팅", "뉴스 속보 소식", "Krakow 총격", "Bbc 소송",
               "BRUNOMARS 공연", "B 소송", "BBC FBI"]
        for t in bad:
            self.assertFalse(M.term_ok(t), t)
        self.assertEqual(M.parse_terms('{"terms": ["브루노 마스", "티케팅", "테디"]}'), ["브루노 마스"])
        with self.assertRaises(ValueError):
            M.parse_terms('{"terms": ["티케팅", "테디"]}')
        self.assertIn("BBC, FBI, NASA", M.TERMS_SYSTEM)

    def test_summary_messages_never_say_key(self):
        for m in M.summary_messages(["P:a", "L:b"], self.sources()) + M.terms_messages(["P:a"], self.sources()):
            self.assertIsNone(M.KEY_WORD.search(m["content"]), m["content"][:80])
        self.assertIn("관련 이름: P:a, L:b", M.summary_messages(["P:a", "L:b"], self.sources())[1]["content"])

    def test_summary_key_word_rewritten_once(self):
        bad = '{"title": "키 크라쿠프 총격", "summary": ["키는 장소다 [1]", "용의자 체포 [2]"]}'
        good = '{"title": "크라쿠프 쇼핑몰 총격", "summary": ["3명 사망 [1]", "용의자 체포 [2]"]}'
        post = FakePost(bad, good)
        r = self.llm(post).card_summary(["L:k"], S, self.sources())
        self.assertEqual((r["status"], r["title"], r["rewritten"]), ("ok", "크라쿠프 쇼핑몰 총격", True))
        msgs = post.calls[1]["payload"]["messages"]
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "user"])
        self.assertEqual(msgs[3]["content"], M.SUMMARY_REWRITE)
        self.assertIsNone(M.KEY_WORD.search(M.SUMMARY_REWRITE))

    def test_summary_key_word_twice_is_rejected(self):
        bad = '{"title": "크라쿠프 총격", "summary": ["관련 키: 크라쿠프 [1]", "용의자 체포 [2]"]}'
        card = {"keys": ["L:k"], "surge_time": S, "sources": self.sources()}
        post = FakePost(bad, bad)
        self.assertIsNone(C.llm_summary(card, self.llm(post)))
        self.assertEqual(len(post.calls), 2)
        self.assertEqual(card["summary_llm_status"]["status"], "rejected")
        self.assertIn("after rewrite", card["summary_llm_status"]["error"])

    def test_key_word_rule_spares_place_names(self):
        for ok in ("키이우 공습", "터키 지진", "키르기스스탄 선거", "스키 대회", "아이를 키우다"):
            self.assertIsNone(M.KEY_WORD.search(ok), ok)
        for bad in ("키: 크라쿠프", "키는 장소", "주요 키가 겹친다", "이 키"):
            self.assertIsNotNone(M.KEY_WORD.search(bad), bad)

    # ------------------------------------------------------------------ z.ai / reasoning models
    def test_empty_content_with_reasoning_only(self):
        body = {"choices": [{"message": {"content": "", "reasoning_content": "Let me think..."},
                             "finish_reason": "length"}], "model": "glm-4.7-flash"}
        post = FakePost(body, {"choices": [{"message": {"content": None}}]})
        llm = self.llm(post)
        r = llm.korean_terms(["L:k"], S, self.sources())
        self.assertEqual((r["status"], r["error"]), ("empty", "empty(추론만)"))
        self.assertIsNone(llm.cached_terms(["L:k"], S))                 # not cached: asked again later
        self.assertEqual(llm.stats["terms"]["empty"], 1)
        r2 = llm.card_summary(["L:k"], S, self.sources())
        self.assertEqual((r2["status"], r2["error"]), ("empty", "empty"))
        rows = self.log_rows()
        self.assertEqual([x["status"] for x in rows], ["empty", "empty"])
        self.assertEqual(rows[0]["reasoning_chars"], len("Let me think..."))
        self.assertEqual([c["payload"]["max_tokens"] for c in post.calls], [800, 1200])
        self.assertNotIn("thinking", post.calls[0]["payload"])          # not z.ai

    def test_zai_disables_thinking(self):
        post = FakePost('{"terms": ["크라쿠프 총격"]}')
        c = M.SolarClient(dict(CFG, base="https://api.z.ai/api/paas/v4"), None, "x", post=post, clock=lambda: 0.0)
        self.assertEqual(c.chat("e", [{"role": "user", "content": "hi"}])["status"], "ok")
        self.assertEqual(post.calls[0]["payload"]["thinking"], {"type": "disabled"})
        self.assertFalse(M.is_zai("https://api.z.ai.evil.test/v1"))

    def test_gemini_reasoning_effort_timeout_and_400_fallback(self):
        import io
        import urllib.error
        gem = dict(CFG, base="https://generativelanguage.googleapis.com/v1beta/openai")
        post = FakePost('{"terms": ["크라쿠프 총격"]}')
        c = M.SolarClient(gem, None, "x", post=post, clock=lambda: 0.0)
        self.assertEqual(c.chat("e", [{"role": "user", "content": "hi"}])["status"], "ok")
        self.assertEqual(post.calls[0]["payload"]["reasoning_effort"], "minimal")
        self.assertNotIn("thinking", post.calls[0]["payload"])
        self.assertEqual((c.timeout, post.calls[0]["timeout"]), (60.0, 60.0))
        self.assertFalse(M.is_gemini("https://generativelanguage.googleapis.com.evil.test/v1"))
        # not Gemini: no reasoning_effort, 20 s
        post2 = FakePost("ok")
        c2 = M.SolarClient(CFG, None, "x", post=post2, clock=lambda: 0.0)
        c2.chat("e", [])
        self.assertNotIn("reasoning_effort", post2.calls[0]["payload"])
        self.assertEqual(c2.timeout, 20.0)
        # 400 on "minimal" -> once more with "low" (no wait), kept for the next call
        def http(code):
            return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b'{"error": {"message": "bad effort"}}'))
        slept = []
        post3 = FakePost(http(400), "first", "second")
        c3 = M.SolarClient(gem, self.log, "x", post=post3, clock=lambda: 0.0, sleep=slept.append)
        self.assertEqual(c3.chat("e", [])["content"], "first")
        self.assertEqual(c3.chat("e", [])["content"], "second")
        self.assertEqual([x["payload"]["reasoning_effort"] for x in post3.calls], ["minimal", "low", "low"])
        self.assertEqual((slept, c3.calls, c3.errors), ([], 2, 0))
        rows = self.log_rows()
        self.assertEqual(rows[0]["retry_with"], {"reasoning_effort": "low"})
        self.assertEqual([r["reasoning_effort"] for r in rows], ["minimal", "low", "low"])
        # 400 again with "low": not retried a second time
        post4 = FakePost(http(400), http(400), "unused")
        c4 = M.SolarClient(gem, None, "x", post=post4, clock=lambda: 0.0, sleep=slept.append)
        self.assertEqual(c4.chat("e", [])["error"], "HTTPError 400: bad effort")
        self.assertEqual(len(post4.calls), 2)
        # 400 for a non-Gemini host: no fallback
        post5 = FakePost(http(400), "unused")
        c5 = M.SolarClient(CFG, None, "x", post=post5, clock=lambda: 0.0)
        self.assertEqual(c5.chat("e", [])["status"], "error")
        self.assertEqual(len(post5.calls), 1)

    def test_json_in_code_block_think_and_prose(self):
        cases = ['설명입니다.\n```json\n{"terms": ["크라쿠프 총격"]}\n```\n끝 {참고}',
                 '<think>{"terms": ["생각 중"]} hmm</think>\n{"terms": ["크라쿠프 총격"]}',
                 'reasoning without open tag</think>답: {"terms": ["크라쿠프 총격"]} 이상입니다 }',
                 'Here you go: {"terms": ["크라쿠프 총격"]}. Also {"x": 1}']
        for txt in cases:
            self.assertEqual(M.parse_terms(txt), ["크라쿠프 총격"], txt)
        txt = '```\n{"title": "크라쿠프 총격", "summary": ["3명 사망 [1]", "용의자 체포 [2]"]}\n```'
        self.assertEqual(M.parse_summary(txt, 5)["cited"], [1, 2])
        with self.assertRaises(ValueError):
            M.extract_json("no {json here")

    def test_429_then_success_with_backoff(self):
        import io
        import urllib.error
        def http(code):
            return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b'{"error": {"message": "busy"}}'))
        slept = []
        post = FakePost(http(429), http(503), '{"terms": ["크라쿠프 총격"]}')
        c = M.SolarClient(CFG, self.log, "korean_terms", post=post, clock=lambda: 0.0, sleep=slept.append)
        llm = M.CardLlm(self.dir, c, None, sleep=slept.append)
        r = llm.korean_terms(["L:k"], S, self.sources())
        self.assertEqual((r["status"], r["terms"]), ("ok", ["크라쿠프 총격"]))
        self.assertEqual(slept, [2.0, 4.0])
        self.assertEqual((c.calls, c.errors, c.failures_in_row), (1, 0, 0))
        self.assertEqual([(x["attempt"], x["status"]) for x in self.log_rows()], [(1, "error"), (2, "error"), (3, "ok")])
        # 4 retryable errors in a row: 3 retries (2, 4, 8 s), then give up; 400 is not retried
        slept.clear()
        c2 = M.SolarClient(CFG, None, "x", post=FakePost(*[http(500)] * 4), clock=lambda: 0.0, sleep=slept.append)
        self.assertEqual(c2.chat("e", [])["status"], "error")
        self.assertEqual((slept, c2.failures_in_row), ([2.0, 4.0, 8.0], 1))
        c3 = M.SolarClient(CFG, None, "x", post=FakePost(http(400)), clock=lambda: 0.0, sleep=slept.append)
        self.assertEqual(c3.chat("e", [])["error"], "HTTPError 400: busy")
        # a retry that would pass the time budget is not made
        slept.clear()
        c4 = M.SolarClient(CFG, None, "x", post=FakePost(http(429)), clock=lambda: 0.0, sleep=slept.append,
                           budget_seconds=3)
        c4.chat("e", [])
        self.assertEqual(slept, [2.0])

    def test_pause_between_events(self):
        slept = []
        ans = ['{"terms": ["가나"]}', '{"title": "제목", "summary": ["a [1]", "b [2]"]}'] * 2
        mk = lambda p, post: M.SolarClient(CFG, None, p, post=post, clock=lambda: 0.0)  # noqa: E731
        post = FakePost(*ans)
        llm = M.CardLlm(self.dir, mk("t", post), mk("s", post), sleep=slept.append)
        for k in ("L:a", "L:b"):
            llm.korean_terms([k], S, self.sources())
            llm.card_summary([k], S, self.sources())
        self.assertEqual(slept, [1.0])


class RecheckWithLlmTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def row(self, eid="E1"):
        return {"event_id": eid, "keys": ["L:krakow, poland"], "surge_time": S, "class": "none_within_7d",
                "sources": M.representative_articles(TITLES)}

    def llm(self, *answers):
        c = M.SolarClient(CFG, None, "korean_terms", post=FakePost(*answers), clock=lambda: 0.0)
        return M.CardLlm(self.dir, c, None, sleep=lambda s: None)

    def rc(self, web, llm):
        return R.Rechecker(self.dir, fetch=web, sleep=lambda s: None, clock=lambda: NOW, llm=llm)

    def test_llm_terms_first_unquoted_union(self):
        web = FakeWeb(feeds={"크라쿠프 총기난사": rss([("a", S + H, "x"), ("b", S + 2 * H, "y")]),
                             "폴란드 총격": rss([("a", S + H, "x"), ("old", S - 3 * D, "z"), ("c", S + 3 * H, "z")])})
        # fake links are news.google.com/a/<position>: "a" is the same article in both feeds
        out = self.rc(web, self.llm('{"terms": ["크라쿠프 총기난사", "폴란드 총격"]}')).run([self.row()])["E1"]
        self.assertEqual((out["term_source"], out["terms"], out["count"]), ("llm", ["크라쿠프 총기난사", "폴란드 총격"], 3))
        self.assertTrue(all("wikidata" not in u for u in web.calls))
        self.assertIn("after%3A", web.calls[0])
        self.assertNotIn("%22", web.calls[0])                                   # no double quotes
        web2 = FakeWeb()
        again = self.rc(web2, self.llm()).run([self.row("E7")])["E7"]            # ids change between runs
        self.assertEqual((again["cached"], again["count"], web2.calls), (True, 3, []))

    def test_llm_failure_falls_back_to_wikidata(self):
        web = FakeWeb(search={"krakow": "Q1"}, labels={"Q1": "크라쿠프"}, feeds={'"크라쿠프"': rss([("a", S + H, "x")])})
        out = self.rc(web, self.llm(TimeoutError("timed out"))).run([self.row()])["E1"]
        self.assertEqual((out["term_source"], out["term"], out["count"]), ("wikidata_ko", "크라쿠프", 1))
        self.assertEqual(out["llm_fallback"]["status"], "error")
        # next run: the LLM answers; the event is checked again with the LLM terms
        web2 = FakeWeb(feeds={"크라쿠프 총기난사": rss([])})
        out2 = self.rc(web2, self.llm('{"terms": ["크라쿠프 총기난사"]}')).run([self.row()])["E1"]
        self.assertEqual((out2["term_source"], out2["count"]), ("llm", 0))

    def test_broken_terms_use_wikidata_and_stay_done(self):
        web = FakeWeb(search={"krakow": "Q1"}, labels={"Q1": "크라쿠프"}, feeds={'"크라쿠프"': rss([])})
        out = self.rc(web, self.llm("모르겠습니다")).run([self.row()])["E1"]
        self.assertEqual((out["term_source"], out["llm_fallback"]["status"]), ("wikidata_ko", "invalid"))
        rc = self.rc(FakeWeb(), self.llm())
        self.assertIsNotNone(rc._done(self.row()))                              # nothing left to do

    def test_waiting_event_keeps_wikidata_result(self):
        web = FakeWeb(search={"krakow": "Q1"}, labels={"Q1": "크라쿠프"}, feeds={'"크라쿠프"': rss([("a", S + H, "x")])})
        self.rc(web, None).run([self.row()])                                     # earlier run without LLM
        rc = R.Rechecker(self.dir, fetch=FakeWeb(), sleep=lambda s: None, clock=lambda: NOW, llm=self.llm(),
                         max_events=0)
        out = rc.run([self.row()])["E1"]
        self.assertEqual((out["status"], out["count"], out["waiting"]), ("ok", 1, "not_checked_limit"))


    def test_all_classes_and_open_window_zero_is_searched_again(self):
        covered = dict(self.row(), **{"class": "0-6h"})
        self.assertEqual(self.rc(FakeWeb(), self.llm()).run([covered]), {})             # default: uncovered only
        llm = self.llm('{"terms": ["크라쿠프 총기난사"]}')
        out = self.rc(FakeWeb(feeds={"크라쿠프 총기난사": rss([])}), llm).run([covered], all_classes=True)["E1"]
        self.assertEqual((out["count"], out["window_open"]), (0, True))

        def at(t, web):
            return R.Rechecker(self.dir, fetch=web, sleep=lambda s: None, clock=lambda: t, llm=self.llm())
        web1 = FakeWeb()
        self.assertTrue(at(NOW + H, web1).run([covered], all_classes=True)["E1"]["cached"])
        self.assertEqual(web1.calls, [])                                                 # 1 h later: cache
        web7 = FakeWeb(feeds={"크라쿠프 총기난사": rss([("a", S + 2 * D + 3 * H, "x")])})
        later = at(NOW + 7 * H, web7).run([covered], all_classes=True)["E1"]
        self.assertEqual((later["cached"], later["count"], len(web7.calls)), (False, 1, 1))   # 7 h: searched again
        web8 = FakeWeb()
        self.assertEqual(at(NOW + 30 * H, web8).run([covered], all_classes=True)["E1"]["count"], 1)
        self.assertEqual(web8.calls, [])                                                 # count >= 1 is kept


class V3StatusTest(unittest.TestCase):
    def test_card_status_from_llm_recheck_else_fallback(self):
        v2 = {"class": "6h-7d", "status_ko": "보도 추정 · 6시간~7일 (+9.0시간)", "estimated": True}
        k = C.korean_status_v3({"status": "ok", "term_source": "llm", "count": 4, "count_label": "4",
                                "terms": ["a b"]}, v2)
        self.assertEqual((k["class"], k["status_ko"], k["rule"]), ("covered", "보도 추정 (Google 뉴스 4건)", "posthoc_v3"))
        k0 = C.korean_status_v3({"status": "ok", "term_source": "llm", "count": 0, "count_label": "0"}, v2)
        self.assertEqual((k0["class"], k0["status_ko"]), ("none_within_7d", "미보도 추정"))
        for rc in (None, {"status": "check_failed"}, {"status": "ok", "term_source": "wikidata_ko", "count": 5}):
            f = C.korean_status_v3(rc, v2)
            self.assertEqual((f["class"], f["v3_pending"]), ("6h-7d", True))
            self.assertEqual(f["status_ko"], v2["status_ko"] + " · Google 뉴스 확인 전")


class L3hSampleTest(unittest.TestCase):
    def events(self):
        out = []
        for i in range(1, 101):
            out.append({"event_id": f"E{i:04d}", "keys": [f"P:k{i}"], "surge_time_utc": "2026-11-10T15:30:00Z",
                        "outlets": 80 if i % 3 == 0 else 5, "class": "none_within_7d" if i % 2 else "0-6h",
                        "window_closed": i <= 90})
        return out

    def test_sample_strata_exclusion_and_seed(self):
        ex = ["E0003", "E0006", "E0001"]
        a = L.sample(self.events(), ex, 50, 20261201)
        self.assertEqual(a, L.sample(self.events(), ex, 50, 20261201))
        self.assertNotEqual([e["event_id"] for e, _ in a], [e["event_id"] for e, _ in L.sample(self.events(), ex, 50, 1)])
        ids = [e["event_id"] for e, _ in a]
        self.assertEqual(len(ids), 30)
        self.assertEqual(ids, sorted(ids))
        self.assertFalse(set(ids) & set(ex))
        self.assertTrue(all(int(i[1:]) <= 90 for i in ids))                    # closed windows only
        labs = [lab for _, lab in a]
        self.assertEqual((labs.count("주요(N=50)"), labs.count("나머지")), (15, 15))
        self.assertTrue(all((e["outlets"] >= 50) == (lab != "나머지") for e, lab in a))
        self.assertEqual({e["class"] for e, _ in a}, {"none_within_7d", "0-6h"})  # any class

    def test_rows_have_no_keys_or_terms(self):
        a = L.sample(self.events(), [], 50, 20261201)
        rows = L.rows(a, {a[0][0]["event_id"]: ["t1", "t2"]})
        self.assertEqual(list(rows[0]), L.COLUMNS)
        self.assertEqual((rows[0]["en_제목1"], rows[0]["en_제목3"], rows[0]["판정(보도 있음/없음)"]), ("t1", "", ""))
        self.assertEqual(rows[0]["surge_날짜(KST)"], "2026-11-11 00:30")
        self.assertEqual(rows[0]["판정_기간(KST)"], "2026-11-10 ~ 2026-11-18")
        flat = json.dumps(rows, ensure_ascii=False)
        self.assertNotIn("P:k", flat)


if __name__ == "__main__":
    unittest.main()
