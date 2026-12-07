"""Late slots: .missing slots of the last 24 h are asked for again on every live update."""
import gzip
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from trendpulse.gkg_live import load_state  # noqa: E402

_spec = importlib.util.spec_from_file_location("gkg_live_update_late",
                                               os.path.join(ROOT, "scripts", "gkg_live_update.py"))
U = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(U)

T0 = datetime(2026, 11, 20, tzinfo=timezone.utc)


def at(i):
    return T0 + i * U.SLOT


class FakeServer:
    """Slot i has 2 + i articles; slots in ``absent`` answer 404. Records every request."""

    def __init__(self, absent=()):
        self.absent = set(absent)
        self.calls = []

    def __call__(self, stream, t):
        stamp = U.stamp_of(t)
        self.calls.append(stamp)
        gz, miss = stream.paths(t)
        i = int((t - T0) / U.SLOT)
        if i in self.absent:
            open(miss, "w").close()
            return {"file": stamp, "status": "missing"}
        with gzip.open(gz, "wt", encoding="utf-8") as f:
            for j in range(2 + i):
                f.write(json.dumps({"id": f"{i}-{j}", "ts": t.strftime("%Y%m%d%H%M%S"), "domain": "a.com",
                                    "url": f"https://a.com/{i}/{j}", "title": "t", "persons": [f"P{j % 3}"],
                                    "orgs": [], "places": [], "themes": [], "tone": None}) + "\n")
        return {"file": stamp, "status": "ok"}


class LateSlotTest(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()
        self.slim = os.path.join(self.out, "ko", "slim", "2026-11-20")

    def tearDown(self):
        shutil.rmtree(self.out)

    def state(self):
        return load_state(os.path.join(self.out, "state", "ko.pkl"))

    def late_log(self):
        p = os.path.join(self.out, "ko", "late_slots.jsonl")
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8") as f:
            return [json.loads(x) for x in f]

    def test_trailing_missing_slot_is_fed_when_it_appears(self):
        srv = FakeServer(absent={7, 8, 9})
        r1 = U.update_stream("ko", self.out, at(9), init_start=at(0), downloader=srv)
        self.assertEqual((r1["slots_fed"], r1["slots_missing_404"], r1["last_slot"]), (7, 3, U.stamp_of(at(9))))
        n1 = self.state()[0].articles
        srv.absent = {7, 9, 10}                                  # slot 8 arrives late; 7 and 9 still absent
        r2 = U.update_stream("ko", self.out, at(10), downloader=srv)
        m = r2["missing_retry"]
        self.assertEqual((m["retried"], m["fed"], m["late_not_applied"], m["still_missing"]),
                         (3, [U.stamp_of(at(8))], [], 2))
        self.assertEqual(m["articles_fed"], 2 + 8)
        eng, _, meta = self.state()
        self.assertEqual(eng.articles, n1 + 10)
        self.assertTrue(os.path.exists(os.path.join(self.slim, "0200.jsonl.gz")))
        self.assertFalse(os.path.exists(os.path.join(self.slim, "0200.missing")))
        self.assertTrue(os.path.exists(os.path.join(self.slim, "0145.missing")))
        self.assertEqual((meta["slots_fed"], meta["slots_missing"]), (8, 3))   # 7, 9, 10 missing
        self.assertEqual(self.late_log()[0]["status"], "fed")
        # slot 7 arrives after slot 8 was fed: kept in late/, engine unchanged
        srv.absent = {9, 10, 11}
        n2 = self.state()[0].articles
        r3 = U.update_stream("ko", self.out, at(11), downloader=srv)
        m = r3["missing_retry"]
        self.assertEqual((m["fed"], m["late_not_applied"]), ([], [U.stamp_of(at(7))]))
        self.assertEqual(self.state()[0].articles, n2)
        self.assertTrue(os.path.exists(os.path.join(self.out, "ko", "late", "2026-11-20", "0145.jsonl.gz")))
        self.assertTrue(os.path.exists(os.path.join(self.slim, "0145.missing")))        # slim = what was fed
        last = self.late_log()[-1]
        self.assertEqual((last["status"], last["status_ko"], last["after_fed_slot"]),
                         ("late_not_applied", "늦게 도착, 미반영", U.stamp_of(at(8))))

    def test_late_slot_not_applied_and_not_downloaded_twice(self):
        srv = FakeServer(absent={5})
        U.update_stream("ko", self.out, at(9), init_start=at(0), downloader=srv)
        n1 = self.state()[0].articles
        srv.absent = set()
        srv.calls.clear()
        r2 = U.update_stream("ko", self.out, at(10), downloader=srv)
        self.assertEqual(r2["missing_retry"]["late_not_applied"], [U.stamp_of(at(5))])
        self.assertEqual(r2["slots_fed"], 1)
        self.assertEqual(self.state()[0].articles, n1 + 12)       # only slot 10, not the late slot 5
        self.assertEqual(srv.calls, [U.stamp_of(at(5)), U.stamp_of(at(10))])
        srv.calls.clear()
        r3 = U.update_stream("ko", self.out, at(11), downloader=srv)
        self.assertEqual(srv.calls, [U.stamp_of(at(11))])          # slot 5 is not asked again
        self.assertEqual((r3["missing_retry"]["retried"], r3["missing_retry"]["late_not_applied"]), (1, []))
        self.assertEqual(len(self.late_log()), 1)

    def test_only_the_last_24_hours_are_retried(self):
        srv = FakeServer(absent={3})
        U.update_stream("ko", self.out, at(9), init_start=at(0), downloader=srv)
        srv.absent, srv.calls = set(), []
        far = at(3) + timedelta(hours=24) + U.SLOT                   # slot 3 is now older than 24 h
        r = U.update_stream("ko", self.out, far, downloader=srv, max_days=0.05)
        self.assertNotIn(U.stamp_of(at(3)), srv.calls)
        self.assertEqual(r["missing_retry"]["retried"], 0)

    def test_still_404_keeps_the_mark(self):
        srv = FakeServer(absent={9})
        U.update_stream("ko", self.out, at(9), init_start=at(0), downloader=srv)
        r = U.update_stream("ko", self.out, at(9), downloader=srv)
        self.assertEqual((r["missing_retry"]["retried"], r["missing_retry"]["still_missing"]), (1, 1))
        self.assertTrue(os.path.exists(os.path.join(self.slim, "0215.missing")))
        self.assertEqual(self.late_log(), [])

    def test_error_keeps_the_mark_for_the_next_run(self):
        srv = FakeServer(absent={9})
        U.update_stream("ko", self.out, at(9), init_start=at(0), downloader=srv)

        def broken(stream, t):
            return {"file": U.stamp_of(t), "status": "error", "error": "timeout"}
        r = U.update_stream("ko", self.out, at(9), downloader=broken)
        self.assertEqual(r["missing_retry"]["errors"], 1)
        self.assertTrue(os.path.exists(os.path.join(self.slim, "0215.missing")))

    def test_first_run_without_any_fed_slot_resumes_without_init_start(self):
        """Fresh clone: the first slot fails, so no state is saved; the next plain run must not crash."""
        def broken(stream, t):
            return {"file": U.stamp_of(t), "status": "error", "error": "no such dir"}
        r1 = U.update_stream("ko", self.out, at(3), init_start=at(0), downloader=broken)
        self.assertEqual((r1["slots_fed"], r1["last_slot"]), (0, None))
        init = os.path.join(self.out, "state", "ko.pkl.init")
        with open(init, encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), U.stamp_of(at(0)))
        r2 = U.update_stream("ko", self.out, at(3), downloader=FakeServer())
        self.assertEqual((r2["from"], r2["slots_fed"]), (U.stamp_of(at(0)), 4))
        self.assertFalse(os.path.exists(init))
        self.assertEqual(self.state()[2]["last_slot"], U.stamp_of(at(3)))
        with self.assertRaises(RuntimeError):       # no state and no .init: still asks for --init-start
            U.update_stream("en", self.out, at(3), downloader=FakeServer())


if __name__ == "__main__":
    unittest.main()
