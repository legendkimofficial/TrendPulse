import hashlib
import importlib.util
import json
import os
import pickle
import random
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from trendpulse import gkg_live as L  # noqa: E402
from trendpulse.gkg import GkgArticle, iter_articles  # noqa: E402
from trendpulse.gkg_engine import GkgEngine, GkgEngineConfig  # noqa: E402

_spec = importlib.util.spec_from_file_location("gkg_live_update",
                                               os.path.join(ROOT, "scripts", "gkg_live_update.py"))
U = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(U)

LIVE = os.path.join(ROOT, "data", "gdelt_live")
HAVE_DATA = all(os.path.isdir(os.path.join(LIVE, s, "slim", d))
                for s in ("en", "ko") for d in ("2026-11-27", "2026-11-28"))
UTC = timezone.utc


def synthetic(n_slots=400, seed=7):
    """Articles over n_slots 15-min slots, with a few empty slots and repeated keys."""
    rng = random.Random(seed)
    t0, out, idx = 1_700_000_100 - 1_700_000_100 % 900, [], 0
    for s in range(n_slots):
        if rng.random() < 0.03:
            continue
        for _ in range(rng.randint(1, 15)):
            keys = tuple(sorted({f"P:k{rng.randint(0, 60)}" for _ in range(rng.randint(1, 4))}))
            out.append(GkgArticle(idx=idx, ts=t0 + s * 900, domain=f"d{rng.randint(0, 9)}.com",
                                  url=f"u{idx}", title="", keys=keys, countries=(), tone=None))
            idx += 1
    return out


def snap_hashes(store):
    def cb(eng, t):
        rows = [(n, v, eng.windows[(n, v)].top(50)) for (n, v) in eng.windows]
        store.append(hashlib.sha256(json.dumps([t, rows, eng.detection], sort_keys=True,
                                               default=str).encode()).hexdigest())
    return cb


def small_cfg():
    return GkgEngineConfig(thresholds=(None, 0.5), new_warmup_days=1.0, trend_warmup_days=2.0,
                           new_min_articles=3, new_min_outlets=2, top_m=50, evidence_top=20,
                           prune_every_hours=2.0)


class StateRoundTripTest(unittest.TestCase):
    def test_split_equals_single_synthetic(self):
        arts = synthetic()
        A, B = [], []
        single = GkgEngine(small_cfg(), on_snapshot=snap_hashes(A))
        single.run(arts)
        cut = len(arts) // 2
        while arts[cut].ts == arts[cut - 1].ts:          # cut on a slot boundary
            cut += 1
        eng = GkgEngine(small_cfg(), on_snapshot=snap_hashes(B))
        for a in arts[:cut]:
            eng.process(a)
        data = L.dumps_state(eng, L.SlotReader(), {"last_slot": "x"})
        eng2, _, meta = L.loads_state(data)
        eng2.on_snapshot = snap_hashes(B)
        for a in arts[cut:]:
            eng2.process(a)
        eng2.finish()
        self.assertEqual(meta, {"last_slot": "x"})
        self.assertGreater(single.windows[("72h", "theta=0.5")].prunes, 0)
        self.assertEqual(A, B)
        self.assertEqual(L.state_digest(single), L.state_digest(eng2))

    def test_state_refuses_classes(self):
        evil = pickle.dumps({"version": 1, "x": os.getcwd}, protocol=5)
        with self.assertRaises(pickle.UnpicklingError):
            L.loads_state(evil)

    def test_atomic_save_leaves_no_tmp(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "s", "en.pkl")
            eng = GkgEngine(small_cfg())
            for a in synthetic(20):
                eng.process(a)
            L.save_state(p, eng, L.SlotReader(), {"last_slot": "1"})
            L.save_state(p, eng, L.SlotReader(), {"last_slot": "2"})
            self.assertEqual(os.listdir(os.path.dirname(p)), ["en.pkl"])
            self.assertEqual(L.load_state(p)[2]["last_slot"], "2")
        finally:
            shutil.rmtree(d)

    def test_evidence_engine_not_saved(self):
        d = tempfile.mkdtemp()
        try:
            eng = GkgEngine(GkgEngineConfig(evidence_path=os.path.join(d, "ev.sqlite")))
            with self.assertRaises(ValueError):
                L.dumps_state(eng, L.SlotReader(), {})
            eng.close()
        finally:
            shutil.rmtree(d)


class LockTest(unittest.TestCase):
    def test_second_lock_refused_and_released(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "x.lock")
            with U.Lock(p):
                with self.assertRaises(U.LockBusy):
                    with U.Lock(p):
                        pass
            self.assertFalse(os.path.exists(p))
            with U.Lock(p):
                pass
        finally:
            shutil.rmtree(d)

    def test_stale_lock_replaced(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "x.lock")
            open(p, "w").close()
            old = os.path.getmtime(p) - 7 * 3600
            os.utime(p, (old, old))
            with U.Lock(p, stale_hours=6):
                pass
        finally:
            shutil.rmtree(d)


def write_missing(stream, t):
    open(stream.paths(t)[1], "w").close()
    return {"file": U.stamp_of(t), "status": "missing"}


class CatchUpOfflineTest(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.out)

    def test_max_seven_days_per_run(self):
        start = datetime(2026, 11, 1, tzinfo=UTC)
        r = U.update_stream("ko", self.out, start + timedelta(days=10), init_start=start,
                            downloader=write_missing)
        self.assertEqual(r["slots_in_range"], 7 * 96)
        self.assertEqual(r["backlog_slots_left"], 3 * 96 + 1)   # latest is inclusive
        self.assertEqual(r["last_slot"], "20261107234500")
        r2 = U.update_stream("ko", self.out, start + timedelta(days=10), downloader=write_missing)
        self.assertEqual(r2["from"], "20261108000000")

    def test_error_slot_stops_and_is_retried(self):
        start = datetime(2026, 11, 1, tzinfo=UTC)
        bad = U.stamp_of(start + 5 * U.SLOT)

        def flaky(stream, t):
            if U.stamp_of(t) == bad:
                return {"file": bad, "status": "error", "error": "timeout"}
            return write_missing(stream, t)
        r = U.update_stream("ko", self.out, start + 9 * U.SLOT, init_start=start, downloader=flaky)
        self.assertEqual(r["last_slot"], U.stamp_of(start + 4 * U.SLOT))
        self.assertIn(bad, r["stopped"])
        r2 = U.update_stream("ko", self.out, start + 9 * U.SLOT, downloader=write_missing)
        self.assertEqual((r2["from"], r2["last_slot"], r2["stopped"]),
                         (bad, U.stamp_of(start + 9 * U.SLOT), None))

    def test_no_state_needs_init_start(self):
        with self.assertRaises(RuntimeError):
            U.update_stream("ko", self.out, datetime(2026, 11, 1, tzinfo=UTC), downloader=write_missing)


@unittest.skipUnless(HAVE_DATA, "needs data/gdelt_live/{en,ko}/slim/2026-11-27..28 (scripts/gkg_streams.py)")
class LiveDataTest(unittest.TestCase):
    """Uses the real 2026-11-27..28 streams made by scripts/gkg_streams.py."""

    def feed_day(self, eng, reader, root, day):
        d = os.path.join(root, "slim", day)
        for n in sorted(os.listdir(d)):
            if n.endswith(".jsonl.gz"):
                for a in reader.read(os.path.join(d, n)):
                    eng.process(a)

    def check_equivalence(self, stream):
        root = os.path.join(LIVE, stream)
        A, B = [], []
        single = GkgEngine(on_snapshot=snap_hashes(A))
        single.run(iter_articles("2026-11-27", "2026-11-28", root=root))
        eng, reader = GkgEngine(on_snapshot=snap_hashes(B)), L.SlotReader()
        self.feed_day(eng, reader, root, "2026-11-27")
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, f"{stream}.pkl")
            L.save_state(p, eng, reader, {"last_slot": "20261127234500"})
            del eng, reader
            eng, reader, _ = L.load_state(p)
        finally:
            shutil.rmtree(d)
        eng.on_snapshot = snap_hashes(B)
        self.feed_day(eng, reader, root, "2026-11-28")
        eng.finish()
        self.assertEqual(single.articles, eng.articles)
        self.assertEqual(len(A), len(B))
        self.assertEqual(A, B)                                  # every snapshot hash
        self.assertEqual(L.state_digest(single), L.state_digest(eng))

    def test_equivalence_ko(self):
        self.check_equivalence("ko")

    def test_equivalence_en(self):
        self.check_equivalence("en")

    def test_catch_up_fills_skipped_slots_once(self):
        src = os.path.join(LIVE, "ko", "slim", "2026-11-27")
        dst = os.path.join(self.out, "ko", "slim", "2026-11-27")
        shutil.copytree(src, dst)
        day0 = datetime(2026, 11, 27, tzinfo=UTC)
        r1 = U.update_stream("ko", self.out, day0 + 20 * U.SLOT, init_start=day0, downloader=self.fail)
        self.assertEqual((r1["slots_fed"] + r1["slots_missing_404"], r1["last_slot"]), (21, "20261127050000"))
        # slots 05:15..07:00 were never processed and are not on disk yet
        removed = [day0 + i * U.SLOT for i in range(21, 29)]
        for t in removed:
            os.remove(os.path.join(dst, t.strftime("%H%M") + ".jsonl.gz"))
        calls = []

        def copy_back(stream, t):
            calls.append(U.stamp_of(t))
            shutil.copy(os.path.join(src, t.strftime("%H%M") + ".jsonl.gz"), stream.paths(t)[0])
            return {"file": U.stamp_of(t), "status": "ok"}
        r2 = U.update_stream("ko", self.out, day0 + 95 * U.SLOT, downloader=copy_back)
        self.assertEqual(calls, [U.stamp_of(t) for t in removed])   # only the gap is downloaded
        self.assertEqual(r2["stopped"], None)
        self.assertEqual(r2["from"], "20261127051500")
        self.assertEqual(r2["last_slot"], "20261127234500")
        self.assertEqual(r1["slots_fed"] + r1["slots_missing_404"] + r2["slots_fed"] + r2["slots_missing_404"], 96)
        n_disk = sum(1 for n in os.listdir(dst) if n.endswith((".jsonl.gz", ".missing")))
        self.assertEqual(96 - n_disk, 0)                            # missing slots: 0
        # same state as one continuous pass over the day (each slot fed exactly once)
        ref, rr = GkgEngine(), L.SlotReader()
        self.feed_day(ref, rr, os.path.join(LIVE, "ko"), "2026-11-27")
        eng, reader, meta = L.load_state(os.path.join(self.out, "state", "ko.pkl"))
        self.assertEqual(eng.articles, ref.articles)
        self.assertEqual(L.state_digest(eng, reader), L.state_digest(ref, rr))
        self.assertEqual(meta["slots_fed"] + meta["slots_missing"], 96)
        # a second run with the same server latest feeds nothing and changes nothing
        r3 = U.update_stream("ko", self.out, day0 + 95 * U.SLOT, downloader=self.fail)
        self.assertEqual((r3["slots_in_range"], r3["slots_fed"]), (0, 0))
        eng3, reader3, _ = L.load_state(os.path.join(self.out, "state", "ko.pkl"))
        self.assertEqual(L.state_digest(eng3, reader3), L.state_digest(ref, rr))

    @staticmethod
    def fail(stream, t):
        raise AssertionError(f"unexpected download of {t}")

    def setUp(self):
        self.out = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.out)


if __name__ == "__main__":
    unittest.main()
