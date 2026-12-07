"""Regression tests for the 2026-12 security review (request guards, site fetcher, alerts, agent, LLM).
Local sockets only; nothing reaches the internet."""
from __future__ import annotations

import http.server
import json
import os
import socket
import threading
import time
import unittest
import urllib.error
from unittest import mock

import app as app_module
from trendpulse import agent, llm
from trendpulse.features.alerts import core as alerts_core
from trendpulse.features.site_keywords import core as site
from tests.test_alerts import stream

PUBLIC_IP = "93.184.216.34"          # never contacted: connections are intercepted below


def public_resolver(host, port, *a, **k):
    """Every name resolves to a public address (what a rebinding attacker's DNS would say first)."""
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, port))]


class LocalServer:
    """A throwaway HTTP server on 127.0.0.1 whose handler is a function of the request path."""

    def __init__(self, handler):
        outer = self
        self.paths: list[str] = []

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def do_GET(self):
                outer.paths.append(self.path)
                handler(self)

            do_POST = do_GET

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


def raw_server(payload: bytes) -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(5)

    def run():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            c.recv(65536)
            c.sendall(payload)
            c.close()
    threading.Thread(target=run, daemon=True).start()
    return s.getsockname()[1]


def route_to_local(port: int, seen: list):
    """Replace the fetcher's connect: record the vetted address, then reach the local test server."""
    real = socket.create_connection

    def connect(address, timeout=None, *a, **k):
        seen.append(address)
        return real(("127.0.0.1", port), timeout)
    return mock.patch.object(site.socket, "create_connection", connect)


class RequestGuardTest(unittest.TestCase):
    def setUp(self):
        self.app = app_module.create_app(stream(), start_date="2016-01-01")
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        self.c = self.app.test_client()

    def test_foreign_host_is_refused_local_names_pass(self):
        self.assertEqual(self.c.get("/api/info", headers={"Host": "evil.example:5000"}).status_code, 403)
        for host in ("localhost:5000", "127.0.0.1:5000", "[::1]:5000"):
            self.assertEqual(self.c.get("/api/info", headers={"Host": host}).status_code, 200, host)
        with mock.patch.dict(os.environ, {"TRENDPULSE_ALLOWED_HOSTS": "mybox.local"}):
            self.assertEqual(self.c.get("/api/info", headers={"Host": "mybox.local:5000"}).status_code, 200)
        self.assertEqual(self.c.get("/api/alerts", headers={"Host": "evil.example"}).status_code, 403)

    def test_cross_site_simple_posts_are_refused(self):
        before = self.c.get("/api/state").get_json()["clock"]["t"]
        r = self.c.post("/api/step", data="x=1", content_type="text/plain")
        self.assertEqual(r.status_code, 415)
        self.assertEqual(self.c.get("/api/state").get_json()["clock"]["t"], before)
        self.assertEqual(self.c.post("/api/demo", data="", content_type="application/x-www-form-urlencoded").status_code, 415)
        self.assertEqual(self.c.post("/api/alerts/rules", data="{}", content_type="text/plain").status_code, 415)

    def test_bad_bodies_are_400_json_not_500(self):
        cases = [("/api/step", "[1]"), ("/api/reset", '"x"'), ("/api/step", '{"n": 1e400}'),
                 ("/api/ask", '{"question": "why?", "keyword": 5}'), ("/api/track", '{"keyword": ["a"]}'),
                 ("/api/site", '{"url": "https://x.example/", "k": 1e400}'),
                 ("/api/alerts/rules", '{"rule": {"keywords": ["zephyr"]}, "since": 1e400}'),
                 ("/api/reset", '{"start_date": "not-a-date"}')]
        for path, body in cases:
            with self.subTest(path=path, body=body):
                r = self.c.post(path, data=body, content_type="application/json")
                self.assertEqual(r.status_code, 400, r.get_data(as_text=True))
                self.assertIn("error", r.get_json())

    def test_body_size_limit(self):
        r = self.c.post("/api/ask", json={"question": "x" * 100_000})
        self.assertEqual(r.status_code, 413)
        self.assertIn("error", r.get_json())

    def test_unexpected_errors_come_back_as_json(self):
        with mock.patch.object(self.app.config["ENGINE"], "state", side_effect=RuntimeError("boom")):
            r = self.c.get("/api/state")
        self.assertEqual(r.status_code, 500)
        self.assertIn("RuntimeError", r.get_json()["error"])

    def test_question_is_capped_before_the_agent(self):
        seen = {}

        def fake_ask(engine, q, kw, lock=None):
            seen["q"] = q
            return {"answer": "", "mode": "offline", "trace": [], "citations": [], "verified": False,
                    "as_of": {"t": 0, "date": ""}, "keyword": kw}
        with mock.patch.object(app_module, "ask", fake_ask):
            self.c.post("/api/ask", json={"question": "가" * 5000})
        self.assertEqual(len(seen["q"]), app_module.MAX_QUESTION)

    def test_long_step_releases_the_lock_between_chunks(self):
        holds = []
        eng = self.app.config["ENGINE"]
        real = eng.step

        def recording_step(n):
            holds.append(n)
            return real(n)
        chunk = 2 * eng.config.snapshot_every
        with mock.patch.object(app_module, "STEP_CHUNK_SNAPSHOTS", 2), mock.patch.object(eng, "step", recording_step):
            self.c.post("/api/step", json={"n": 5 * chunk})
        self.assertGreater(len(holds), 1)
        self.assertTrue(all(n <= chunk for n in holds))


class SiteFetchTest(unittest.TestCase):
    def test_connection_goes_to_the_vetted_ip_only(self):
        srv = LocalServer(lambda h: (h.send_response(200), h.send_header("Content-Type", "text/html"),
                                     h.end_headers(), h.wfile.write(b"<h1>Public headline words here today</h1>")))
        seen = []
        with route_to_local(srv.port, seen):
            got = site.fetch(f"http://news.example:{srv.port}/", resolver=public_resolver)
        srv.close()
        self.assertEqual(seen, [(PUBLIC_IP, srv.port)])          # no second DNS lookup, no other address
        self.assertIn(b"Public headline", got["body"])

    def test_refused_hosts(self):
        for host in ("[::127.0.0.1]", "[::7f00:1]", "[64:ff9b::a9fe:a9fe]", "[::ffff:0:7f00:1]", "[2002:7f00:1::1]",
                     "[2001::1]", "127.0.0.1", "[::1]", "169.254.169.254", "0x7f000001", "2130706433", "[fc00::1]"):
            with self.subTest(host=host), self.assertRaises(site.SiteError):
                site.check_url(f"http://{host}:8000/")
        with self.assertRaises(site.SiteError):
            site.check_url("http://local%68ost:8000/", resolver=public_resolver)

    def test_redirect_to_a_private_address_is_refused(self):
        srv = LocalServer(lambda h: (h.send_response(302), h.send_header("Location", "http://127.0.0.1:9/x"), h.end_headers()))
        with route_to_local(srv.port, []), self.assertRaises(site.SiteError) as ctx:
            site.fetch(f"http://news.example:{srv.port}/", resolver=public_resolver)
        srv.close()
        self.assertIn("내부망", str(ctx.exception))

    def test_total_deadline_against_a_dripping_server(self):
        def drip(h):
            h.send_response(200)
            h.send_header("Content-Type", "text/html")
            h.end_headers()
            for _ in range(20):
                try:
                    h.wfile.write(b"x")
                    h.wfile.flush()
                except OSError:
                    return
                time.sleep(0.25)
        srv = LocalServer(drip)
        t0 = time.monotonic()
        with route_to_local(srv.port, []), self.assertRaises(site.SiteError) as ctx:
            site.fetch(f"http://news.example:{srv.port}/drip", resolver=public_resolver, timeout=1.0)
        self.assertLess(time.monotonic() - t0, 2.5)
        self.assertEqual(ctx.exception.status, 504)
        srv.close()

    def test_pasted_urls_with_spaces_and_korean_are_encoded(self):
        srv = LocalServer(lambda h: (h.send_response(200), h.end_headers(), h.wfile.write(b"ok")))
        with route_to_local(srv.port, []):
            site.fetch(f"http://news.example:{srv.port}/뉴스 속보?q=a b", resolver=public_resolver)
        srv.close()
        self.assertEqual(srv.paths, ["/%EB%89%B4%EC%8A%A4%20%EC%86%8D%EB%B3%B4?q=a%20b"])

    def test_broken_http_responses_become_site_errors(self):
        payloads = {"not http": b"SSH-2.0-OpenSSH_9.6\r\n",
                    "bad chunk": b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\nabc\r\n",
                    "truncated": b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n100\r\nabc",
                    "long header": b"HTTP/1.1 200 OK\r\nX: " + b"a" * 70000 + b"\r\n\r\nhi"}
        for name, payload in payloads.items():
            port = raw_server(payload)
            with self.subTest(name), route_to_local(port, []), self.assertRaises(site.SiteError):
                site.fetch(f"http://news.example:{port}/", resolver=public_resolver)


class FeedParsingTest(unittest.TestCase):
    ITEMS = "".join(f"<item><title>Headline number {i} &e;</title></item>" for i in range(3))

    def test_entity_declarations_refused_however_hidden(self):
        utf16 = f'<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE rss [<!ENTITY e "X">]><rss><channel>{self.ITEMS}</channel></rss>'
        padded = f'<?xml version="1.0"?><!--{"p" * 70000}--><!DOCTYPE rss [<!ENTITY e "X">]><rss><channel>{self.ITEMS}</channel></rss>'
        for body in (utf16.encode("utf-16"), padded.encode()):
            with self.assertRaises(site.SiteError):
                site.parse_feed(body)

    def test_plain_doctype_without_entities_still_reads(self):
        feed = (b'<?xml version="1.0"?><!DOCTYPE rss PUBLIC "-//Netscape Communications//DTD RSS 0.91//EN" '
                b'"http://my.netscape.com/publish/formats/rss-0.91.dtd"><rss version="0.91"><channel>'
                b'<item><title>Old style feed still works fine</title><link>https://x/1</link></item></channel></rss>')
        self.assertEqual(site.parse_feed(feed)[0]["title"], "Old style feed still works fine")

    def test_odd_charsets_and_dates(self):
        for enc in ("idna", "punycode", "base64"):
            site.decode(b"<meta charset=" + enc.encode() + b">" + b"A" * 1000)
        for d in ("0001-01-01T00:00:00+05:00", "9999-12-31T23:59:59-05:00"):
            self.assertIsNone(site.parse_date(d))


class AlertValidationTest(unittest.TestCase):
    def test_null_fields_take_defaults(self):
        raw = {"trigger": "top_entry", "keywords": ["trump"], "top": 10, "first_only": True, "min_ratio": None,
               "min_count": None, "window_days": None, "within_days": 3, "active_from": None, "active_to": None,
               "cooldown_days": 1, "min_evidence": None, "daily_cap": 1, "parser": "claude"}
        rule, _ = alerts_core.validate(raw, 20)
        self.assertEqual((rule.min_count, rule.window_days, rule.min_ratio, rule.within_days, rule.parser),
                         (5, 3, 3.0, 3, "claude"))

    def test_string_booleans_and_bad_numbers(self):
        self.assertFalse(alerts_core.validate({"keywords": ["trump"], "first_only": "false"}, 20)[0].first_only)
        self.assertTrue(alerts_core.validate({"keywords": ["trump"], "first_only": "true"}, 20)[0].first_only)
        for bad in ({"trigger": "burst", "keywords": ["trump"], "min_ratio": "nan"},
                    {"keywords": ["trump"], "top": 1e400}, {"keywords": ["trump"], "top": "inf"},
                    {"keywords": ["trump"], "first_only": "maybe"}):
            with self.subTest(bad=bad), self.assertRaises(alerts_core.RuleError):
                alerts_core.validate(bad, 20)

    def test_parser_field_is_whitelisted(self):
        rule, _ = alerts_core.validate({"keywords": ["trump"], "parser": "P" * 100_000}, 20)
        self.assertEqual(rule.parser, "manual")


class AgentToolArgsTest(unittest.TestCase):
    def setUp(self):
        self.app = app_module.create_app(stream(), start_date="2016-01-01")
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        self.c = self.app.test_client()
        self.c.post("/api/step", json={"n": 150})

    def ask_with(self, tool_calls):
        state = {"i": 0, "bodies": []}

        def post(url, key, body, timeout=60):
            state["i"] += 1
            state["bodies"].append(body)
            if state["i"] == 1:
                return {"choices": [{"message": {"content": "", "tool_calls": tool_calls}}]}
            return {"choices": [{"message": {"content": "done"}}]}
        env = {"LLM_API_KEY": "fake", "LLM_BASE_URL": "http://127.0.0.1:9/v1", "LLM_MODEL": "fake",
               "ZAI_API_KEY": "", "ANTHROPIC_API_KEY": "", "UPSTAGE_API_KEY": "", "LLM_PROVIDER": ""}
        with mock.patch.dict(os.environ, env), mock.patch.object(agent, "_post", post):
            r = self.c.post("/api/ask", json={"question": "what is hot?"})
        return r, state

    def call(self, i, name, args):
        return {"id": str(i), "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}

    def test_bad_argument_types_become_tool_errors(self):
        for args in ({"keyword": 123}, {"keyword": "zephyr", "limit": float("inf")}, {"keyword": ["a"]}):
            name = "search_related_news" if "limit" in args else "get_keyword_stats"
            with self.subTest(args=args):
                r, _ = self.ask_with([self.call(1, name, args)])
                self.assertEqual(r.status_code, 200)
                self.assertTrue(any("오류" in t["summary"] for t in r.get_json()["trace"]))

    def test_tool_calls_per_round_are_capped_but_all_answered(self):
        calls = [self.call(i, "get_keyword_stats", {"keyword": "zephyr"}) for i in range(30)]
        r, state = self.ask_with(calls)
        self.assertEqual(r.status_code, 200)
        ran = [t for t in r.get_json()["trace"] if t["tool"] == "get_keyword_stats" and "앱이 먼저" not in t["summary"]]
        self.assertEqual(len(ran), agent.MAX_CALLS_PER_ROUND)
        answered = [m["tool_call_id"] for m in state["bodies"][1]["messages"] if m["role"] == "tool"]
        self.assertTrue({str(i) for i in range(30)} <= set(answered))


class LlmRedirectTest(unittest.TestCase):
    def test_api_key_is_not_sent_on_redirect(self):
        stolen = LocalServer(lambda h: (h.send_response(200), h.end_headers(), h.wfile.write(b"{}")))
        redirect = LocalServer(lambda h: (h.send_response(302), h.send_header("Location", f"http://127.0.0.1:{stolen.port}/x"),
                                          h.end_headers()))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            llm.post(f"http://127.0.0.1:{redirect.port}/v1/chat/completions", "sk-TEST", {"x": 1}, timeout=5)
        self.assertEqual(ctx.exception.code, 302)
        self.assertEqual(stolen.paths, [])
        stolen.close()
        redirect.close()


if __name__ == "__main__":
    unittest.main()
