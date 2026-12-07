"""Site keywords: URL safety, feed/HTML parsing, ranking, LLM verification, API. No network."""
from __future__ import annotations

import json
import socket
import unittest
from unittest import mock

from trendpulse.features.site_keywords import core as sk

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Demo</title>
<item><title>Hurricane Milton Nears Florida Coast</title><link>https://news.example/a</link>
  <pubDate>Wed, 09 Oct 2024 12:00:00 +0000</pubDate><description>&lt;p&gt;Storm &amp;amp; surge&lt;/p&gt;</description></item>
<item><title>Florida Orders Evacuations Before Hurricane Milton</title><link>https://news.example/b</link>
  <pubDate>Wed, 09 Oct 2024 08:00:00 +0000</pubDate></item>
<item><title>Hurricane Milton Makes Landfall</title><link>https://news.example/c</link>
  <pubDate>Thu, 10 Oct 2024 02:00:00 +0000</pubDate></item>
<item><title>Election Polls Tighten In Pennsylvania</title><link>https://news.example/d</link>
  <pubDate>Mon, 30 Sep 2024 09:00:00 +0000</pubDate></item>
<item><title>Pennsylvania Election Officials Prepare</title><link>https://news.example/e</link>
  <pubDate>Mon, 30 Sep 2024 10:00:00 +0000</pubDate></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>A</title>
<entry><title>Han Kang Wins Nobel Prize In Literature</title><link rel="alternate" href="/nobel"/>
  <updated>2024-10-10T11:00:00Z</updated><summary>Korean author</summary></entry>
<entry><title>Nobel Prize Surprise For Han Kang</title><link href="https://b.example/2"/>
  <published>2024-10-10T12:30:00+09:00</published></entry>
</feed>"""

PAGE = """<html><head><title>Example News</title>
<link rel="alternate" type="application/rss+xml" href="/rss.xml"></head>
<body><nav><a href="/a">Read the full story about everything here today</a></nav>
<h2><a href="/s1">Quincy Jones Dies At 91</a></h2>
<a href="/s2">Tributes Pour In For Quincy Jones Across Music</a>
<a href="/more">Read more</a><script>var x = "<a>Fake headline from script tag here</a>";</script>
<footer><a href="/f">Privacy policy and terms of use for this site</a></footer></body></html>"""


def public_dns(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def fake_fetcher(pages: dict):
    def fetcher(url, max_bytes=sk.MAX_BYTES):
        if url not in pages:
            raise sk.SiteError("HTTP 404", 502)
        body, ctype = pages[url]
        return {"url": url, "status": 200, "content_type": ctype, "body": body, "truncated": False}
    return fetcher


class UrlSafetyTest(unittest.TestCase):
    def check(self, url, ip="93.184.216.34"):
        return sk.check_url(url, lambda h, p, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, p))])

    def test_public_https_ok(self):
        self.assertEqual(self.check("https://news.example/rss").hostname, "news.example")

    def test_blocks_schemes_userinfo_and_private_addresses(self):
        for url in ("file:///etc/passwd", "ftp://x.example/", "javascript:alert(1)", "https://u:p@x.example/"):
            with self.assertRaises(sk.SiteError, msg=url):
                self.check(url)
        for ip in ("127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "100.64.0.1", "::1", "::ffff:127.0.0.1"):
            with self.assertRaises(sk.SiteError, msg=ip):
                self.check("http://internal.example/", ip)

    def test_blocks_if_any_address_is_private(self):
        mixed = lambda h, p, type=0: [(2, 1, 6, "", ("93.184.216.34", p)), (2, 1, 6, "", ("10.1.1.1", p))]  # noqa: E731
        with self.assertRaises(sk.SiteError):
            sk.check_url("https://mixed.example/", mixed)

    def test_unknown_host(self):
        def nx(h, p, type=0):
            raise socket.gaierror("nx")
        with self.assertRaises(sk.SiteError) as cm:
            sk.check_url("https://nope.invalid/", nx)
        self.assertEqual(cm.exception.status, 502)


class ParseTest(unittest.TestCase):
    def test_rss(self):
        items = sk.parse_feed(RSS)
        self.assertEqual(len(items), 5)
        self.assertEqual(items[0]["link"], "https://news.example/a")
        self.assertEqual(items[0]["date"], "2024-10-09T12:00:00Z")
        self.assertEqual(items[0]["summary"], "Storm & surge")

    def test_atom_relative_link_and_timezone(self):
        items = sk.parse_feed(ATOM, "https://a.example/feed")
        self.assertEqual(items[0]["link"], "https://a.example/nobel")
        self.assertEqual(items[1]["date"], "2024-10-10T03:30:00Z")

    def test_entity_declarations_refused(self):
        bomb = b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa">]><rss><channel><item><title>&a;</title></item></channel></rss>'
        with self.assertRaises(sk.SiteError):
            sk.parse_feed(bomb)

    def test_html_headlines_skip_menus_scripts_and_short_links(self):
        items, feeds, title = sk.parse_html(PAGE, "https://news.example/")
        titles = [it["title"] for it in items]
        self.assertEqual(titles, ["Quincy Jones Dies At 91", "Tributes Pour In For Quincy Jones Across Music"])
        self.assertEqual(items[0]["link"], "https://news.example/s1")
        self.assertEqual(feeds, ["https://news.example/rss.xml"])
        self.assertEqual(title, "Example News")

    def test_korean_page_decoding(self):
        body = '<html><head><meta charset="euc-kr"></head><body><h2>한강 노벨문학상 수상</h2></body></html>'.encode("cp949")
        text = sk.decode(body, "text/html")
        items, _, _ = sk.parse_html(text, "https://kr.example/")
        self.assertEqual(items[0]["title"], "한강 노벨문학상 수상")

    def test_feed_sniffing(self):
        self.assertTrue(sk.looks_like_feed(RSS))
        self.assertTrue(sk.looks_like_feed(b"<feed>", ""))
        self.assertTrue(sk.looks_like_feed(b"...", "application/rss+xml; charset=utf-8"))
        self.assertFalse(sk.looks_like_feed(PAGE.encode(), "text/html"))


class RankTest(unittest.TestCase):
    def items(self):
        items = sk.parse_feed(RSS)
        for i, it in enumerate(items, 1):
            it["id"] = i
        return items

    def test_counts_once_per_headline_and_absorbs_words(self):
        rows = {r["keyword"]: r for r in sk.rank_keywords(self.items(), k=20)}
        self.assertEqual(rows["hurricane milton"]["count"], 3)
        self.assertNotIn("milton", rows)            # fully covered by "hurricane milton"
        self.assertEqual(rows["pennsylvania"]["count"], 2)

    def test_newer_headlines_weigh_more(self):
        rows = sk.rank_keywords(self.items(), k=20)
        order = [r["keyword"] for r in rows]
        # both appear twice-or-more, but the election items are ten days older
        self.assertLess(order.index("florida"), order.index("pennsylvania"))
        self.assertEqual(rows[0]["rank"], 1)


class LlmKeywordTest(unittest.TestCase):
    prov = {"name": "glm", "label": "GLM", "base": "https://api.z.ai/api/paas/v4", "model": "glm-4.7-flash",
            "key": "k", "forced_tools": False, "json_mode": True, "extra": {}, "timeout": 5}

    def items(self):
        items = [{"title": t, "link": None, "date": None, "summary": ""} for t in
                 ["한강 노벨문학상 수상", "노벨문학상 한강, 한국 작가 최초", "Hurricane Milton Hits Florida"]]
        for i, it in enumerate(items, 1):
            it["id"] = i
        return items

    def test_keeps_only_keywords_found_in_titles_and_recounts(self):
        reply = {"keywords": [
            {"keyword": "한강", "evidence": [1], "note": "작가"},          # app counts 2, not 1
            {"keyword": "노벨 문학상", "evidence": [1, 2]},                 # spacing differs -> still matched
            {"keyword": "기후 위기", "evidence": [3]},                      # not in any title -> dropped
            {"keyword": "hurricane milton", "evidence": [99]},             # bad evidence id, still in title 3
            "Florida"]}

        def post(url, key, body, timeout=60):
            self.assertEqual(body["response_format"], {"type": "json_object"})
            self.assertIn("[1] 한강 노벨문학상 수상", body["messages"][1]["content"])
            return {"choices": [{"message": {"content": "```json\n" + json.dumps(reply, ensure_ascii=False) + "\n```"}}]}

        res = sk.llm_keywords(self.items(), self.prov, k=10, post=post)
        kws = {r["keyword"]: r for r in res["keywords"]}
        self.assertEqual(kws["한강"]["count"], 2)
        self.assertEqual(kws["노벨 문학상"]["items"], [1, 2])
        self.assertFalse(kws["hurricane milton"]["evidence_ok"])
        self.assertIn("Florida", kws)
        self.assertEqual([d["keyword"] for d in res["dropped"]], ["기후 위기"])


class AnalyzeTest(unittest.TestCase):
    def test_page_with_feed_link_uses_feed(self):
        pages = {"https://news.example/": (PAGE.encode(), "text/html; charset=utf-8"),
                 "https://news.example/rss.xml": (RSS, "application/rss+xml")}
        res = sk.analyze("news.example/", fetcher=fake_fetcher(pages))
        self.assertEqual(res["source"]["kind"], "feed (page link)")
        self.assertEqual(res["source"]["items"], 5)
        self.assertTrue(res["source"]["decayed"])
        self.assertNotIn("llm", res)

    def test_robots_disallow(self):
        pages = {"https://news.example/robots.txt": (b"User-agent: *\nDisallow: /", "text/plain"),
                 "https://news.example/": (PAGE.encode(), "text/html")}
        with self.assertRaises(sk.SiteError) as cm:
            sk.analyze("https://news.example/", fetcher=fake_fetcher(pages))
        self.assertEqual(cm.exception.status, 403)

    def test_no_headlines(self):
        pages = {"https://empty.example/": (b"<html><body><a href='/x'>Home</a></body></html>", "text/html")}
        with self.assertRaises(sk.SiteError) as cm:
            sk.analyze("https://empty.example/", fetcher=fake_fetcher(pages))
        self.assertEqual(cm.exception.status, 422)

    def test_llm_without_key_reports_instead_of_failing(self):
        pages = {"https://news.example/rss.xml": (RSS, "application/rss+xml")}
        with mock.patch.dict("os.environ", {"ZAI_API_KEY": "", "UPSTAGE_API_KEY": "", "LLM_API_KEY": ""}):
            res = sk.analyze("https://news.example/rss.xml", use_llm=True, fetcher=fake_fetcher(pages))
        self.assertIn("error", res["llm"])
        self.assertTrue(res["keywords"])

    def test_non_english_warning(self):
        page = "<html><body>" + "".join(f"<h2>한국 뉴스 제목 {i}번째 기사입니다</h2>" for i in range(5)) + "</body></html>"
        pages = {"https://kr.example/": (page.encode(), "text/html; charset=utf-8")}
        res = sk.analyze("https://kr.example/", fetcher=fake_fetcher(pages))
        self.assertTrue(any("영어 제목" in w for w in res["warnings"]))

    def test_redirect_to_private_address_is_blocked(self):
        # fetch() re-checks every hop: simulate a public host whose redirect points at localhost
        with self.assertRaises(sk.SiteError):
            sk.check_url("http://localhost:5000/api/state")


class SiteApiTest(unittest.TestCase):
    def setUp(self):
        import app as app_module
        from trendpulse.data import Article
        from trendpulse.text import phrases, tokenize
        arts = [Article(i, "2016-01-%02d" % (1 + i % 28), h, "", "POLITICS", f"https://x/{i}",
                        tuple(tokenize(h)), tuple(phrases(h)))
                for i, h in enumerate(["Trump Rally Draws Crowd", "Clinton Wins Debate"] * 30)]
        self.app_module = app_module
        self.client = app_module.create_app(arts, start_date="2016-01-01").test_client()

    def test_site_endpoint_validation_and_success(self):
        self.assertEqual(self.client.post("/api/site", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/site", json={"url": "https://x.example", "k": "a"}).status_code, 400)
        fake = {"source": {"kind": "feed"}, "items": [], "keywords": [], "warnings": []}
        with mock.patch.object(sk, "analyze", return_value=fake) as m:
            r = self.client.post("/api/site", json={"url": "https://x.example/rss", "k": 500, "llm": True})
        self.assertEqual(r.status_code, 200)
        m.assert_called_once_with("https://x.example/rss", k=50, use_llm=True)

    def test_site_endpoint_maps_site_errors(self):
        with mock.patch.object(sk, "analyze", side_effect=sk.SiteError("내부망", 400)):
            r = self.client.post("/api/site", json={"url": "http://127.0.0.1/"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "내부망")

    def test_info_reports_provider_without_key(self):
        with mock.patch.dict("os.environ", {"ZAI_API_KEY": "secret", "LLM_API_KEY": ""}):
            info = self.client.get("/api/info").get_json()
        self.assertEqual(info["llm"]["label"], "GLM")
        self.assertNotIn("secret", json.dumps(info))


if __name__ == "__main__":
    unittest.main()
