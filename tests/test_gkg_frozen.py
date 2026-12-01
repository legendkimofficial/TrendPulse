"""--frozen screen, scripts/freeze_snapshot.py, committed snapshot and LLM cache copies, v3 rescore."""
import glob
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import app_gkg  # noqa: E402
import freeze_snapshot as FS  # noqa: E402
from trendpulse import gkg_agent  # noqa: E402
from trendpulse.gkg_cards import demo_payload  # noqa: E402
from trendpulse.gkg_live_snapshot import demo_snapshot  # noqa: E402

NOW = 1796128954.0
LLM_ENV = {"LLM_API_KEY": "test-key-not-real", "LLM_BASE_URL": "https://llm.invalid/v1", "LLM_MODEL": "m",
           "UPSTAGE_API_KEY": "test-key-not-real"}


def write_live(d: str, updated_utc: str = "2026-12-01T12:42:34Z") -> None:
    cards, status = demo_payload(NOW)
    status = {**status, "updated_utc": updated_utc}
    for name, obj in (("cards.json", cards), ("status.json", status), ("snapshot.json", demo_snapshot(NOW))):
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)


class FreezeScriptTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.src, self.dst = os.path.join(self.dir, "live"), os.path.join(self.dir, "frozen")
        os.makedirs(self.src)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_copies_three_files_and_records_times(self):
        write_live(self.src)
        meta = FS.freeze(self.src, self.dst, now=NOW + 60, command="python scripts/freeze_snapshot.py")
        for name in FS.FILES:
            with open(os.path.join(self.src, name), "rb") as a, open(os.path.join(self.dst, name), "rb") as b:
                self.assertEqual(a.read().replace(b"\r\n", b"\n"), b.read())
        self.assertEqual(meta["generated_utc"], "2026-12-01T12:42:34Z")
        self.assertEqual(meta["frozen_utc"], "2026-12-01T12:43:34Z")
        with open(os.path.join(self.dst, FS.META), encoding="utf-8") as f:
            self.assertEqual(json.load(f), meta)
        self.assertEqual(sorted(os.listdir(self.dst)), sorted(FS.FILES + (FS.META,)))   # no .tmp left

    def test_crlf_source_is_written_with_lf(self):
        write_live(self.src)
        with open(os.path.join(self.src, "status.json"), "wb") as f:     # a Windows text-mode file
            f.write(json.dumps({"updated_utc": "2026-12-01T12:42:34Z"}, indent=1).encode().replace(b"\n", b"\r\n"))
        FS.freeze(self.src, self.dst)
        with open(os.path.join(self.dst, "status.json"), "rb") as f:
            raw = f.read()
        self.assertNotIn(b"\r", raw)
        self.assertEqual(json.loads(raw)["updated_utc"], "2026-12-01T12:42:34Z")

    def test_missing_or_broken_file_leaves_destination_unchanged(self):
        write_live(self.src)
        os.remove(os.path.join(self.src, "snapshot.json"))
        with self.assertRaises(FileNotFoundError):
            FS.freeze(self.src, self.dst)
        self.assertFalse(os.path.exists(self.dst))
        write_live(self.src)
        with open(os.path.join(self.src, "status.json"), "w", encoding="utf-8") as f:
            f.write("{half")
        with self.assertRaises(ValueError):
            FS.freeze(self.src, self.dst)
        self.assertFalse(os.path.exists(self.dst))


class FrozenAppTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        write_live(self.dir)
        FS.freeze(self.dir, self.dir, now=NOW)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def client(self):
        return app_gkg.create_live_app(frozen=True, frozen_root=self.dir).test_client()

    def test_banner_and_status(self):
        c = self.client()
        html = c.get("/").get_data(as_text=True)
        self.assertIn("고정 스냅샷 (2026-12-01 21:42 KST) · 실시간 아님", html)
        self.assertNotIn("live-demo-banner", html)
        s = c.get("/api/live/status").get_json()
        self.assertEqual(s["status"], "ok")
        self.assertEqual(s["frozen"]["generated_utc"], "2026-12-01T12:42:34Z")
        self.assertGreater(c.get("/api/live/cards?filter=all").get_json()["total"], 0)
        self.assertEqual(c.get("/api/live/tab?tab=new").get_json()["status"], "ok")

    def test_live_screen_has_no_banner(self):
        html = app_gkg.create_live_app(os.path.join(self.dir, "cards.json"), os.path.join(self.dir, "status.json"),
                                       snapshot_path=os.path.join(self.dir, "snapshot.json")).test_client().get("/")
        self.assertNotIn("고정 스냅샷", html.get_data(as_text=True))

    def test_no_model_call_even_with_keys(self):
        with mock.patch.dict(os.environ, LLM_ENV), \
                mock.patch.object(gkg_agent, "_solar", side_effect=AssertionError("model API called")):
            c = self.client()
            self.assertFalse(c.get("/api/live/tab?tab=new").get_json()["llm"]["enabled"])
            r = c.post("/api/live/ask", json={"question": "가장 큰 이슈는?"}).get_json()
        self.assertEqual(r["mode"], "offline")
        self.assertTrue(r["answer"])

    def test_missing_snapshot_waits_with_freeze_hint(self):
        os.remove(os.path.join(self.dir, "snapshot.json"))
        r = self.client().get("/api/live/tab?tab=new").get_json()
        self.assertEqual(r["status"], "waiting")
        self.assertIn("freeze_snapshot.py", r["message"])

    def test_demo_and_frozen_together_refused(self):
        with self.assertRaises(ValueError):
            app_gkg.create_live_app(demo=True, frozen=True, frozen_root=self.dir)


class FrozenArgsTest(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(app_gkg.parse_args(["--frozen"])[1], "frozen")
        self.assertEqual(app_gkg.parse_args([])[1], "live")
        for bad in (["--frozen", "--demo"], ["--frozen", "--live"], ["--frozen", "--archive-2024"]):
            with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                app_gkg.parse_args(bad)

    def test_kst_text(self):
        self.assertEqual(app_gkg.kst_text("2026-12-01T16:30:00Z"), "2026-12-02 01:30 KST")
        self.assertIsNone(app_gkg.kst_text(None))


SECRET = re.compile(r"(?i)(authorization|bearer\s|api[_-]?key|@gmail|[A-Za-z]:[\\/]+Users[\\/])")


class CommittedFilesTest(unittest.TestCase):
    """What a fresh clone needs: the frozen snapshot and the LLM cache copies, intact and without keys."""

    def test_frozen_snapshot_matches_its_record(self):
        import hashlib
        d = os.path.join(ROOT, "data", "frozen")
        with open(os.path.join(d, FS.META), encoding="utf-8") as f:
            meta = json.load(f)
        for name in FS.FILES:
            with open(os.path.join(d, name), "rb") as f:
                raw = f.read()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), meta["files"][name]["sha256"], name)
            json.loads(raw.decode("utf-8"))
        info = app_gkg.frozen_info(d)
        self.assertTrue(info["generated_kst"].endswith("KST"))

    def test_frozen_app_starts_on_committed_snapshot(self):
        c = app_gkg.create_live_app(frozen=True).test_client()
        self.assertIn("실시간 아님", c.get("/").get_data(as_text=True))
        self.assertEqual(c.get("/api/live/status").get_json()["status"], "ok")

    def test_no_keys_or_personal_paths(self):
        files = glob.glob(os.path.join(ROOT, "experiments", "results", "gkg", "live", "llm_cache", "*", "*.json"))
        files += [os.path.join(ROOT, "data", "frozen", n) for n in FS.FILES + (FS.META,)]
        self.assertGreaterEqual(len(files), 7)
        for p in files:
            with open(p, encoding="utf-8") as f:
                text = f.read()
            self.assertIsNone(SECRET.search(text), p)


class RescoreTest(unittest.TestCase):
    """python scripts/gkg_eval_v3.py rescore reproduces eval_v3 from committed files only."""

    def setUp(self):
        import gkg_eval_v3
        self.m = gkg_eval_v3
        self.cwd = os.getcwd()
        os.chdir(ROOT)
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        os.chdir(self.cwd)
        shutil.rmtree(self.dir)

    def test_committed_files_reproduce_the_scores(self):
        with mock.patch("builtins.print"):
            self.assertEqual(self.m.stage_rescore(), 0)

    def test_changed_cache_is_reported(self):
        with open(self.m.LLM_CACHE_COPY, encoding="utf-8") as f:
            cache = json.load(f)
        k = sorted(cache)[0]
        cache[k] = {**cache[k], "terms": ["다른 검색어"]}
        p = os.path.join(self.dir, "llm_terms.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
        with mock.patch("builtins.print"):
            self.assertEqual(self.m.stage_rescore(cache_file=p), 1)


if __name__ == "__main__":
    unittest.main()
