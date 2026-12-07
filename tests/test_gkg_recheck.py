import json
import os
import shutil
import sys
import tempfile
import unittest
from email.utils import format_datetime
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from trendpulse import gkg_recheck as R  # noqa: E402

H, D = 3600, 86400
S = 1_796_000_000                                  # surge time
NOW = S + 2 * D


def rss(items):
    body = "".join(
        f"<item><title>{t}</title><link>https://news.google.com/a/{i}</link>"
        f"<pubDate>{format_datetime(datetime.fromtimestamp(ts, timezone.utc), usegmt=True)}</pubDate>"
        f'<source url="https://www.{src}.com">{src}</source></item>'
        for i, (t, ts, src) in enumerate(items))
    return f'<?xml version="1.0"?><rss><channel><title>x</title>{body}</channel></rss>'.encode()


class FakeWeb:
    """URL -> bytes; records calls; raises for URLs mapped to an Exception."""

    def __init__(self, labels=None, search=None, feeds=None):
        self.labels, self.search, self.feeds = labels or {}, search or {}, feeds or {}
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        q = dict(__import__("urllib.parse").parse.parse_qsl(url.split("?", 1)[1]))
        if "wikidata" in url and q["action"] == "wbsearchentities":
            hit = self.search.get(q["search"])
            if isinstance(hit, Exception):
                raise hit
            return json.dumps({"search": [{"id": hit}] if hit else []}).encode()
        if "wikidata" in url and q["action"] == "wbgetentities":
            ko = self.labels.get(q["ids"])
            return json.dumps({"entities": {q["ids"]: {"labels": {"ko": {"value": ko}} if ko else {}}}}).encode()
        feed = self.feeds.get(q["q"].split(" after:")[0])        # feeds keyed by the quoted term
        if isinstance(feed, Exception) or feed is None:
            raise feed or OSError("no feed")
        return feed


class RecheckTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.sleeps = []

    def tearDown(self):
        shutil.rmtree(self.dir)

    def make(self, web, **kw):
        return R.Rechecker(self.dir, fetch=web, sleep=self.sleeps.append, clock=lambda: NOW, **kw)

    def test_ko_label_and_window(self):
        web = FakeWeb(search={"lee jae-myung": "Q1"}, labels={"Q1": "이재명"},
                      feeds={'"이재명"': rss([("in", S + H, "a"), ("before", S - D - 1, "b"),
                                                       ("edge", S - D, "c"), ("after", S + 7 * D + 1, "d")])})
        res = self.make(web).check_key("P:lee jae-myung", S, "E1")
        self.assertEqual((res["term"], res["term_source"], res["qid"], res["status"]), ("이재명", "wikidata_ko", "Q1", "ok"))
        self.assertEqual((res["feed_items"], res["count"]), (4, 2))
        self.assertEqual([a["title"] for a in res["articles"]], ["edge", "in"])
        self.assertEqual(res["articles"][1]["source"], "a")
        self.assertEqual(self.sleeps, [1.0, 1.0])                         # 3 calls, a pause between each

    def test_no_ko_label_or_no_entity_uses_english(self):
        web = FakeWeb(search={"acme corp": "Q2", "nobody": None}, labels={},
                      feeds={'"acme corp"': rss([]), '"nobody"': rss([])})
        rc = self.make(web)
        self.assertEqual(rc.check_key("O:acme corp", S, "E1")["term_source"], "no_ko_label")
        r = rc.check_key("P:nobody", S, "E2")
        self.assertEqual((r["term"], r["term_source"], r["count"]), ("nobody", "no_entity", 0))

    def test_place_uses_first_part(self):
        self.assertEqual(R.english_name("L:sendai, miyagi, japan"), "sendai")
        self.assertEqual(R.english_name("O:bank of korea"), "bank of korea")

    def test_failures(self):
        web = FakeWeb(search={"x": OSError("timeout")}, feeds={})
        r = self.make(web).check_key("P:x", S, "E1")
        self.assertEqual((r["term"], r["term_source"], r["status"]), ("x", "lookup_failed", "check_failed"))
        # failures are not cached: a second run asks again
        web2 = FakeWeb(search={"x": None}, feeds={'"x"': rss([("in", S, "a")])})
        r2 = self.make(web2).check_key("P:x", S, "E1")
        self.assertEqual((r2["status"], r2["count"], r2["cached"]), ("ok", 1, False))
        bad = FakeWeb(search={"y": None}, feeds={'"y"': b"<rss><channel><item>"})  # broken XML
        self.assertEqual(self.make(bad).check_key("P:y", S, "E3")["status"], "check_failed")

    def test_cache(self):
        web = FakeWeb(search={"kim": "Q3"}, labels={"Q3": "김"}, feeds={'"김"': rss([("in", S, "a")])})
        self.make(web).check_key("P:kim", S, "E1")
        n = len(web.calls)
        r = self.make(web).check_key("P:kim", S, "E1")                   # new object, same cache files
        self.assertEqual((len(web.calls), r["cached"], r["count"]), (n, True, 1))
        self.make(web).check_key("P:kim", S + D, "E9")                    # term cached, RSS asked again
        self.assertEqual(len(web.calls), n + 1)

    def test_cache_key_is_key_and_surge_only(self):
        web = FakeWeb(search={"kim": "Q3"}, labels={"Q3": "김"}, feeds={'"김"': rss([("in", S, "a")])})
        self.make(web).check_key("P:kim", S, "C-1201-17-aaaa")
        n = len(web.calls)
        r = self.make(web).check_key("P:kim", S, "E0042")              # another row id: same cache entry
        self.assertEqual((len(web.calls), r["cached"]), (n, True))
        self.assertEqual(R.rss_cache_key("P:kim", S), f"{R.RSS_QUERY_VERSION}|P:kim|{S}")
        rows = [{"event_id": "C-x", "keys": ["P:kim"], "surge_time": S, "class": "none_within_7d"}]
        self.assertEqual(self.make(FakeWeb()).run(rows)["C-x"]["cached"], True)

    def test_wikidata_zero_is_refreshed_after_six_hours(self):
        class InvalidLlm:
            def cached_terms(self, *args):
                return {"status": "invalid"}

            korean_terms = cached_terms

        for llm in (None, InvalidLlm()):
            with self.subTest(llm_fallback=llm is not None):
                now = [NOW]
                web = FakeWeb(search={"kim": "Q3"}, labels={"Q3": "김"}, feeds={'"김"': rss([])})
                cache = os.path.join(self.dir, "invalid" if llm else "no_llm")
                rc = R.Rechecker(cache, fetch=web, sleep=lambda _: None, clock=lambda: now[0], llm=llm)
                rows = [{"event_id": "E1", "keys": ["P:kim"], "surge_time": S}]
                first = rc.run(rows, all_classes=True)["E1"]
                self.assertEqual((first["term_source"], first["count"]), ("wikidata_ko", 0))
                n = len(web.calls)
                now[0] += R.ZERO_REFRESH_SECONDS - 1
                self.assertTrue(rc.run(rows, all_classes=True)["E1"]["cached"])
                self.assertEqual(len(web.calls), n)
                web.feeds['"김"'] = rss([("new Korean coverage", NOW + H, "a")])
                now[0] += 2
                updated = rc.run(rows, all_classes=True)["E1"]
                self.assertEqual((updated["count"], updated["cached"]), (1, False))
                self.assertEqual(len(web.calls), n + 1)           # Korean label reused; RSS searched again

    def test_expired_zero_is_not_served_when_refresh_is_limited_or_fails(self):
        now = [NOW]
        web = FakeWeb(search={"kim": "Q3"}, labels={"Q3": "김"}, feeds={'"김"': rss([])})
        rc = R.Rechecker(self.dir, fetch=web, sleep=lambda _: None, clock=lambda: now[0])
        rows = [{"event_id": "E1", "keys": ["P:kim"], "surge_time": S}]
        rc.run(rows, all_classes=True)
        now[0] += R.ZERO_REFRESH_SECONDS + 1
        rc.max_events = 0
        waiting = rc.run(rows, all_classes=True)["E1"]
        self.assertEqual(waiting["status"], "not_checked_limit")
        self.assertNotIn("count", waiting)
        rc.max_events = 1
        web.feeds['"김"'] = OSError("RSS unavailable")
        failed = rc.run(rows, all_classes=True)["E1"]
        self.assertEqual(failed["status"], "check_failed")
        self.assertNotIn("count", failed)

    def test_closed_window_zero_remains_cached(self):
        now = S + 8 * D
        web = FakeWeb(search={"kim": "Q3"}, labels={"Q3": "김"}, feeds={'"김"': rss([])})
        rc = R.Rechecker(self.dir, fetch=web, sleep=lambda _: None, clock=lambda: now)
        first = rc.check_key("P:kim", S)
        self.assertFalse(first["window_open"])
        n = len(web.calls)
        now += 2 * D
        self.assertTrue(rc.check_key("P:kim", S)["cached"])
        self.assertEqual(len(web.calls), n)

    def test_old_cache_entries_with_event_ids_are_found(self):
        old = {"status": "ok", "term": "박", "term_source": "wikidata_ko", "count": 4, "articles": []}
        c = R.JsonCache(os.path.join(self.dir, "rss_recheck.json"))
        c.set(f"{R.RSS_QUERY_VERSION}|E0009|P:park|{S}", old)
        c.set(f"{R.RSS_QUERY_VERSION}|E0010|P:park|{S + D}", dict(old, count=9))   # other surge: not this one
        web = FakeWeb()
        r = self.make(web).check_key("P:park", S, "C-new")
        self.assertEqual((r["cached"], r["count"], web.calls), (True, 4, []))
        self.assertEqual(R.JsonCache(os.path.join(self.dir, "rss_recheck.json")).get(R.rss_cache_key("P:park", S))["count"], 4)

    def test_run_only_none_events_and_limit(self):
        feeds = {f'"k{i}"': rss([("in", S, "a")]) for i in range(5)}
        web = FakeWeb(search={f"k{i}": None for i in range(5)}, feeds=feeds)
        rows = [{"event_id": f"E{i}", "keys": [f"P:k{i}", "P:other"], "surge_time": S,
                 "class": "none_within_7d" if i != 1 else "0-6h"} for i in range(5)]
        before = json.dumps(rows, sort_keys=True)
        out = self.make(web, max_events=2).run(rows)
        self.assertEqual(json.dumps(rows, sort_keys=True), before)       # rows (L2 classes) unchanged
        self.assertNotIn("E1", out)
        self.assertEqual([out[e]["status"] for e in ("E0", "E2", "E3", "E4")],
                         ["ok", "ok", "not_checked_limit", "not_checked_limit"])
        out2 = self.make(web, max_events=2).run(rows)                     # next run: cached ones free
        self.assertEqual([out2[e]["status"] for e in ("E0", "E2", "E3", "E4")], ["ok", "ok", "ok", "ok"])

    def test_rss_url_after_before(self):
        url = R.rss_url("이재명", S - D, S + 7 * D)                         # S = 2026-11-30 00:53 UTC
        q = dict(__import__("urllib.parse").parse.parse_qsl(url.split("?", 1)[1]))
        self.assertEqual(q["q"], '"이재명" after:2026-11-28 before:2026-12-08')
        self.assertEqual((q["hl"], q["gl"], q["ceid"]), ("ko", "KR", "KR:ko"))

    def test_count_label(self):
        self.assertEqual(R.count_label(100, 100), "100+")
        self.assertEqual(R.count_label(82, 100), "82+")
        self.assertEqual(R.count_label(36, 52), "36")
        many = rss([(f"t{i}", S + i * 60, "a") for i in range(100)])
        web = FakeWeb(search={"busy": None}, feeds={'"busy"': many})
        self.assertEqual(self.make(web).check_key("P:busy", S, "E1")["count_label"], "100+")


def http_error(code, retry_after=None):
    import email.message
    import urllib.error
    h = email.message.Message()
    if retry_after is not None:
        h["Retry-After"] = str(retry_after)
    return urllib.error.HTTPError("https://www.wikidata.org/w/api.php", code, "x", h, None)


class RetryTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def run_with(self, errors):
        """The first Wikidata calls raise ``errors`` in order, then calls succeed."""
        sleeps, calls = [], []
        ok = FakeWeb(search={"seoul": "Q8684"}, labels={"Q8684": "서울"}, feeds={'"서울"': rss([]), '"seoul"': rss([])})

        def fetch(url):
            calls.append(url)
            if "wikidata" in url and errors:
                raise errors.pop(0)
            return ok(url)
        rc = R.Rechecker(self.dir, fetch=fetch, sleep=sleeps.append, clock=lambda: NOW, pause=0)
        return rc.check_key("L:seoul, south korea", S, "E1"), [x for x in sleeps if x], calls

    def test_retry_after_header_then_success(self):
        res, sleeps, _ = self.run_with([http_error(429, 5), http_error(503)])
        self.assertEqual((res["term"], res["term_source"]), ("서울", "wikidata_ko"))
        self.assertEqual(sleeps, [5.0, 4.0])                               # Retry-After, then the 2nd default wait

    def test_three_retries_then_failure(self):
        res, sleeps, calls = self.run_with([http_error(429)] * 4)
        self.assertEqual((res["term"], res["term_source"]), ("seoul", "lookup_failed"))
        self.assertEqual(sleeps, [2.0, 4.0, 8.0])
        self.assertEqual(sum("wikidata" in c for c in calls), 4)          # 1 try + 3 retries
        self.assertEqual(res["status"], "ok")                              # RSS still asked with the English name

    def test_other_errors_not_retried(self):
        res, sleeps, calls = self.run_with([http_error(404)])
        self.assertEqual((res["term_source"], sleeps), ("lookup_failed", []))
        self.assertEqual(sum("wikidata" in c for c in calls), 1)


if __name__ == "__main__":
    unittest.main()
