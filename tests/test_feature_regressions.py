"""Integration regressions for alert accounting, snoozing, and untrusted site input."""
from __future__ import annotations

import json
import socket
import threading
import time
import unittest
from datetime import date, timedelta
from unittest import mock

from tests.test_alerts import engine, run
from trendpulse.features.alerts import TrendEngineSource, core as alerts
from trendpulse.features.site_keywords import core as site


class AlertRegressionTest(unittest.TestCase):
    def test_preview_counts_events_and_keywords_older_than_retained_history(self):
        class Source:
            top_max = 10
            reentry_gap = 1
            index = 0

            def subscribe(self, callback):
                self.callback = callback

            def current_top(self):
                return []

            def vocab(self):
                return None

            def clock(self):
                return self.index, (date(2026, 1, 1) + timedelta(days=self.index // 50)).isoformat()

            def related(self, keyword, limit):
                return []

        class Replay:
            def replay(self, days):
                source = Source()

                def play():
                    for i in range(250):
                        source.index = i
                        source.callback([(f"topic{i}", 1.0)], True)

                return source, play, "2026-01-01", "2026-01-06"

        result = alerts.backtest(Replay(), {"daily_cap": 50}, days=5)
        self.assertEqual((result["count"], result["keywords"], result["per_day"]), (250, 250, 50.0))
        self.assertEqual(len(result["alerts"]), 8)
        self.assertEqual(result["alerts"][-1]["keyword"], "topic249")

    def test_paused_absorbed_word_does_not_alert_on_resume(self):
        eng = engine(phrases=True)
        book = alerts.AlertBook(TrendEngineSource(eng)).attach()
        rule, _ = book.add({"keywords": ["zephyr"], "top": 5})
        book.pause(rule.id, True)
        run(eng, until="2016-01-14")
        self.assertIn("zephyr arrives", dict(eng.rank_snaps[-1][2]))
        book.pause(rule.id, False)
        run(eng)
        self.assertEqual(book.alerts, [])

    def test_paused_mention_condition_does_not_alert_on_resume(self):
        eng = engine()
        book = alerts.AlertBook(TrendEngineSource(eng)).attach()
        rule, _ = book.add({"trigger": "mentions", "keywords": ["zephyr"],
                            "min_count": 5, "window_days": 3})
        book.pause(rule.id, True)
        run(eng, until="2016-01-14")
        book.pause(rule.id, False)
        run(eng)
        self.assertEqual(book.alerts, [])

    def test_stream_vocabulary_accepts_exact_entity_names(self):
        vocab = {"bank of japan", "김 정은", "ai"}
        rule, warnings = alerts.validate({"keywords": ["  Bank  Of Japan ", "김 정은", "ai"]}, 20, vocab)
        self.assertEqual(rule.keywords, ["bank of japan", "김 정은", "ai"])
        self.assertEqual(warnings, [])
        with self.assertRaises(alerts.RuleError):
            alerts.validate({"keywords": ["bank of canada"]}, 20, vocab)


class _SlowResponse:
    """A single local connection whose headers/body arrive in separate timed writes."""

    def __init__(self, chunks, interval):
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(1)
        self.port = self.socket.getsockname()[1]
        self.stop = threading.Event()

        def serve():
            try:
                conn, _ = self.socket.accept()
                with conn:
                    conn.recv(65536)
                    for chunk in chunks:
                        if self.stop.is_set():
                            break
                        conn.sendall(chunk)
                        if self.stop.wait(interval):
                            break
            except OSError:
                pass

        self.thread = threading.Thread(target=serve, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.socket.close()
        self.thread.join(timeout=2)


class SiteDeadlineRegressionTest(unittest.TestCase):
    @staticmethod
    def resolver(host, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    def test_header_drips_obey_total_deadline(self):
        chunks = [b"HTTP/1.1 200 OK\r\n"] + [b"X-Drip: value\r\n"] * 25 + [b"\r\nbody"]
        with _SlowResponse(chunks, 0.04) as server:
            connect = socket.create_connection
            with mock.patch.object(site.socket, "create_connection",
                                   lambda address, timeout=None: connect(("127.0.0.1", server.port), timeout)):
                started = time.monotonic()
                with self.assertRaises(site.SiteError) as exc:
                    site.fetch("http://news.example/", resolver=self.resolver, timeout=0.2)
                self.assertEqual(exc.exception.status, 504)
                self.assertLess(time.monotonic() - started, 0.65)

    def test_chunked_body_drips_obey_total_deadline(self):
        chunks = [b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"]
        chunks += [b"1\r\nx\r\n"] * 25 + [b"0\r\n\r\n"]
        with _SlowResponse(chunks, 0.04) as server:
            connect = socket.create_connection
            with mock.patch.object(site.socket, "create_connection",
                                   lambda address, timeout=None: connect(("127.0.0.1", server.port), timeout)):
                started = time.monotonic()
                with self.assertRaises(site.SiteError) as exc:
                    site.fetch("http://news.example/", resolver=self.resolver, timeout=0.2)
                self.assertEqual(exc.exception.status, 504)
                self.assertLess(time.monotonic() - started, 0.65)

    def test_slow_dns_is_bounded_and_never_connects_after_timeout(self):
        unblock = threading.Event()
        slots = threading.BoundedSemaphore(1)
        calls = []

        def blocked(*args, **kwargs):
            calls.append(args)
            unblock.wait(2)
            return self.resolver(*args, **kwargs)

        try:
            with mock.patch.object(site, "_DNS_SLOTS", slots), mock.patch.object(site.socket, "create_connection") as connect:
                for _ in range(2):
                    started = time.monotonic()
                    with self.assertRaises(site.SiteError) as exc:
                        site.fetch("http://news.example/", resolver=blocked, timeout=0.15)
                    self.assertEqual(exc.exception.status, 504)
                    self.assertLess(time.monotonic() - started, 0.5)
                self.assertEqual(len(calls), 1)  # the second lookup cannot spawn another stuck worker
                unblock.set()
                self.assertTrue(slots.acquire(timeout=2))
                slots.release()
                connect.assert_not_called()
        finally:
            unblock.set()


class SiteEvidenceRegressionTest(unittest.TestCase):
    def test_llm_evidence_requires_complete_english_expressions(self):
        items = [{"id": 1, "title": "Russia said the awards ceremony starts in NewYork"},
                 {"id": 2, "title": "AI brings new tools to New York"}]
        response = {"keywords": [{"keyword": k, "evidence": [1]} for k in ("AI", "war", "us", "New York")]}
        prov = {"name": "llm", "label": "Test", "key": "unused", "base": "https://example.invalid/v1",
                "model": "test", "forced_tools": False, "json_mode": True, "extra": {}, "timeout": 1}

        def post(*args, **kwargs):
            return {"choices": [{"message": {"content": json.dumps(response)}}]}

        result = site.llm_keywords(items, prov, post=post)
        kept = {row["keyword"]: row for row in result["keywords"]}
        self.assertEqual(set(kept), {"AI", "New York"})
        self.assertEqual(kept["AI"]["items"], [2])
        self.assertEqual(kept["New York"]["items"], [2])
        self.assertFalse(kept["AI"]["evidence_ok"])
        self.assertEqual({row["keyword"] for row in result["dropped"]}, {"war", "us"})
        self.assertTrue(site._contains("노벨 문학상", "한강 노벨문학상 수상"))
        self.assertTrue(site._contains("U.S.", "U.S. economy grows"))
        self.assertFalse(site._contains("U.S.", "History of the U.S.S.R. explained"))


if __name__ == "__main__":
    unittest.main()
