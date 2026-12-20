"""Static web copy of the frozen screen (scripts/build_static_site.py, GitHub Pages)."""
import json
import os
import re
import tempfile
import unittest

import app_gkg
from scripts.build_static_site import build, fnv1a


class Fnv1aTest(unittest.TestCase):
    def test_known_vectors(self):
        # FNV-1a 32-bit reference values; gkg_live.js fnv1a() implements the same loop
        self.assertEqual(fnv1a(""), "811c9dc5")
        self.assertEqual(fnv1a("a"), "e40c292c")
        self.assertEqual(fnv1a("foobar"), "bf9cf968")

    def test_utf8_bytes(self):
        self.assertEqual(len(fnv1a("L:서울")), 8)
        self.assertNotEqual(fnv1a("L:서울"), fnv1a("L:서을"))


class StaticSiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = os.path.join(cls.tmp.name, "site")
        cls.summary = build(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def read(self, *parts):
        with open(os.path.join(self.out, *parts), encoding="utf-8") as f:
            return f.read()

    def test_index_is_static_page(self):
        html = self.read("index.html")
        self.assertIn('data-static="1"', html)
        self.assertIn("고정 스냅샷 (2026-12-01 21:57 KST)", html)
        self.assertIn("python app_gkg.py</code>로 15분마다 갱신", html)   # why the date is fixed
        self.assertIn('src="static/gkg_live.js', html)
        self.assertIsNone(re.search(r'(href|src)="/', html), "paths must be relative for a project page")
        self.assertNotIn('id="askForm"', html)
        self.assertIn("#처음부터-검증하기-새로-받은-저장소-네트워크api-키-불필요", html)   # README heading anchor
        self.assertNotIn("data-tp-feature", html)
        for name in ("style.css", "gkg_live.css", "gkg_live.js", os.path.join("..", ".nojekyll")):
            self.assertTrue(os.path.exists(os.path.join(self.out, "static", name)), name)

    def test_cards_match_frozen_counts(self):
        self.assertEqual(self.summary["cards"], {"uncovered_0": 15, "uncovered_1": 6, "all_0": 66, "all_1": 66})
        d = json.loads(self.read("data", "cards_uncovered_1.json"))
        self.assertEqual((d["total"], d["uncovered"], d["hidden"]), (66, 15, 9))
        self.assertIn("headline", d["cards"][0])

    def test_every_listed_key_has_a_detail_file(self):
        for tab in app_gkg.LIVE_TABS:
            for kind in app_gkg.KINDS:
                d = json.loads(self.read("data", f"tab_{tab}_{kind}.json"))
                self.assertEqual(d["status"], "ok")
                for r in d["rows"]:
                    detail = json.loads(self.read("data", "key", fnv1a(r["key"]) + ".json"))
                    self.assertEqual(detail["key"], r["key"])
        self.assertGreaterEqual(self.summary["key_files"], self.summary["listed_keys"])

    def test_summary_records_inputs(self):
        s = json.loads(self.read("site.json"))
        with open(os.path.join(app_gkg.FROZEN_ROOT, "frozen.json"), encoding="utf-8") as f:
            frozen = json.load(f)
        recorded = {k: v["sha256"] if isinstance(v, dict) else v for k, v in frozen.get("files", {}).items()}
        for name, sha in s["inputs_sha256"].items():
            if name in recorded:
                self.assertEqual(sha, recorded[name], name)

    def test_server_page_unchanged(self):
        html = app_gkg.create_live_app(frozen=True).test_client().get("/").get_data(as_text=True)
        self.assertNotIn("data-static", html)
        self.assertIn('id="askForm"', html)
        self.assertIn('src="/static/gkg_live.js', html)
        self.assertIn("data-tp-feature", html)


if __name__ == "__main__":
    unittest.main()
