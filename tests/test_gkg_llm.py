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
        return M.CardLlm(self.dir, mk("korean_terms"), mk("card_summary"))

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
        return M.CardLlm(self.dir, c, None)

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
