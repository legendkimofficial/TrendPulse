"""Live update robustness: stale locks, the recheck time budget, HTTP timeouts."""
import importlib.util
import inspect
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from trendpulse import gkg_recheck as R  # noqa: E402

_spec = importlib.util.spec_from_file_location("gkg_live_update_robust",
                                               os.path.join(ROOT, "scripts", "gkg_live_update.py"))
U = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(U)


def dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


class LockTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "live_update.lock")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def write(self, pid, minutes_old=0.0):
        with open(self.path, "w") as f:
            f.write(f"pid {pid} at 2026-11-30T14:19:02+00:00\n")
        t = time.time() - minutes_old * 60
        os.utime(self.path, (t, t))

    def test_pid_alive(self):
        self.assertTrue(U.pid_alive(os.getpid()))
        self.assertFalse(U.pid_alive(dead_pid()))
        self.assertFalse(U.pid_alive(0))

    def test_lock_of_dead_process_is_replaced_at_once(self):
        self.write(dead_pid(), minutes_old=1)
        with U.Lock(self.path):
            self.assertEqual(U.lock_pid(self.path), os.getpid())
        self.assertFalse(os.path.exists(self.path))

    def test_live_fresh_lock_refuses(self):
        self.write(os.getpid(), minutes_old=5)
        with self.assertRaises(U.LockBusy):
            with U.Lock(self.path):
                pass
        self.assertTrue(os.path.exists(self.path))          # someone else's lock is left alone

    def test_live_lock_is_never_replaced_because_of_age(self):
        for age in (29, 31, 24 * 60):
            with self.subTest(minutes_old=age):
                self.write(os.getpid(), minutes_old=age)
                with self.assertRaises(U.LockBusy):
                    with U.Lock(self.path):
                        pass
                self.assertEqual(U.lock_pid(self.path), os.getpid())
        os.remove(self.path)
        with U.Lock(self.path):                         # failed acquisitions released their OS guard
            pass

    def child(self, body):
        code = ("import os, sys\n"
                "sys.path.insert(0, sys.argv[1])\n"
                "from gkg_live_update import Lock, LockBusy\n" + body)
        return subprocess.run([sys.executable, "-c", code, os.path.abspath(os.path.join(ROOT, "scripts")), self.path],
                              capture_output=True, text=True, timeout=10)

    def test_os_guard_blocks_another_process_even_if_metadata_is_removed(self):
        with U.Lock(self.path):
            os.remove(self.path)
            p = self.child("try:\n    with Lock(sys.argv[2]): pass\nexcept LockBusy:\n    sys.exit(3)\n")
            self.assertEqual(p.returncode, 3, p.stderr)
        with U.Lock(self.path):                         # the first owner's release is safe and complete
            pass

    def test_abrupt_process_exit_releases_os_guard(self):
        p = self.child("with Lock(sys.argv[2]):\n    os._exit(0)\n")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.exists(self.path))
        with U.Lock(self.path):                         # dead metadata recovered without waiting 30 minutes
            self.assertEqual(U.lock_pid(self.path), os.getpid())

    def test_release_preserves_replacement_metadata(self):
        replacement = f"pid {os.getpid()} at replacement token another-owner\n"
        with U.Lock(self.path):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(replacement)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), replacement)
        os.remove(self.path)
        with U.Lock(self.path):
            pass

    def test_same_instance_cannot_be_reentered(self):
        lock = U.Lock(self.path)
        with lock:
            with self.assertRaises(U.LockBusy):
                lock.__enter__()
            with self.assertRaises(U.LockBusy):
                with U.Lock(self.path):
                    pass
        lock.__exit__()                                 # releasing twice is harmless

    def test_lock_without_pid_uses_age_only(self):
        open(self.path, "w").close()
        with self.assertRaises(U.LockBusy):
            with U.Lock(self.path):
                pass
        t = time.time() - 31 * 60
        os.utime(self.path, (t, t))
        with U.Lock(self.path):
            pass

    def test_default_is_30_minutes(self):
        self.assertEqual(U.STALE_MINUTES, 30.0)
        self.assertEqual(U.Lock(self.path).stale, 1800)


class FakeClockHttp:
    """Each request takes ``cost`` seconds of fake time; sleeps advance the clock too."""

    def __init__(self, cost):
        self.t, self.cost, self.urls, self.sleeps = 1_000_000.0, cost, [], []

    def clock(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s

    def fetch(self, url):
        self.urls.append(url)
        self.t += self.cost
        if "wikidata" in url and "wbsearchentities" in url:
            return b'{"search": []}'
        return b"<rss><channel></channel></rss>"


def rows(n):
    return [{"event_id": f"E{i:04d}", "class": "none_within_7d", "keys": [f"P:person {i}"], "surge_time": 1_795_000_000.0}
            for i in range(n)]


class RecheckBudgetTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_budget_leaves_the_rest_for_the_next_run(self):
        h = FakeClockHttp(cost=25.0)                        # wikidata + rss = 2 calls (+1 s pause) per event
        rc = R.Rechecker(self.dir, fetch=h.fetch, sleep=h.sleep, clock=h.clock, budget_seconds=180)
        out = rc.run(rows(10))
        st = [out[f"E{i:04d}"]["status"] for i in range(10)]
        self.assertEqual(st[:3], ["ok", "ok", "ok"])
        self.assertIn("not_checked_time", st)
        self.assertEqual(st[st.index("not_checked_time"):], ["not_checked_time"] * (10 - st.index("not_checked_time")))
        self.assertLessEqual(h.t - 1_000_000.0, 180 + 25)   # no call starts after the deadline
        # next run: the checked events come from the cache, the rest are checked now
        h2 = FakeClockHttp(cost=1.0)
        rc2 = R.Rechecker(self.dir, fetch=h2.fetch, sleep=h2.sleep, clock=h2.clock, budget_seconds=180)
        out2 = rc2.run(rows(10))
        self.assertTrue(all(out2[f"E{i:04d}"]["status"] == "ok" for i in range(10)))
        self.assertTrue(out2["E0000"]["cached"])

    def test_cached_results_are_served_after_the_budget(self):
        h = FakeClockHttp(cost=1.0)
        R.Rechecker(self.dir, fetch=h.fetch, sleep=h.sleep, clock=h.clock).run(rows(2))
        h2 = FakeClockHttp(cost=500.0)                      # first new call uses the whole budget
        out = R.Rechecker(self.dir, fetch=h2.fetch, sleep=h2.sleep, clock=h2.clock, budget_seconds=180).run(rows(4))
        # events 0-1 come from the cache; event 2's first call (500 s) uses the budget, so its RSS call is refused
        self.assertEqual([out[f"E{i:04d}"]["status"] for i in range(4)], ["ok", "ok", "not_checked_time", "not_checked_time"])
        self.assertEqual(len(h2.urls), 1)

    def test_long_retry_after_is_not_waited_for(self):
        h = FakeClockHttp(cost=1.0)

        def throttled(url):
            raise urllib.error.HTTPError(url, 429, "slow down", {"Retry-After": "3600"}, None)
        terms = R.KoreanTerms(os.path.join(self.dir, "t.json"), R._Http(throttled, h.sleep, 0.0, h.clock))
        res = terms.term("someone")
        self.assertEqual(res["source"], "lookup_failed")
        self.assertEqual(h.sleeps, [])                      # did not sleep 3600 s

    def test_wait_respects_the_deadline(self):
        h = FakeClockHttp(cost=1.0)
        http = R._Http(h.fetch, h.sleep, 1.0, h.clock)
        http.deadline = h.t + 10
        with self.assertRaises(R.TimeBudgetExceeded):
            http.wait(15)


class TimeoutTest(unittest.TestCase):
    def test_every_http_helper_uses_20_seconds(self):
        import gdelt_download as gd
        import l0_check
        self.assertEqual(inspect.signature(gd.fetch).parameters["timeout"].default, 20)       # GDELT, USGS, GDACS
        self.assertEqual(inspect.signature(l0_check.http_get).parameters["timeout"].default, 20)
        self.assertEqual(inspect.signature(R.http_get).parameters["timeout"].default, 20.0)   # Wikidata, Google News
        self.assertEqual(R.BUDGET_SECONDS, 180.0)


if __name__ == "__main__":
    unittest.main()
