import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

_SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "scripts")
_spec = importlib.util.spec_from_file_location("gkg_streams", os.path.join(_SCRIPTS, "gkg_streams.py"))
gs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gs)


def row(domain="fnnews.com", trans="srclc:kor;eng:GT-KOR 1.0", collection="1", gid="1"):
    cols = [""] * 27
    cols[0], cols[1], cols[2], cols[3], cols[4] = gid, "20261129000000", collection, domain, f"https://{domain}/a{gid}"
    cols[25] = trans
    cols[26] = "<PAGE_TITLE>제목</PAGE_TITLE>"
    return "\t".join(cols) + "\n"


def make_zip(path, lines):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("x.csv", "".join(lines))


class KoreanDomainTest(unittest.TestCase):
    def test_kr_suffix_and_listed(self):
        for d in ("yna.co.kr", "en.yna.co.kr", "chosun.co.kr", "KBS.CO.KR", "koreaherald.com",
                  "koreatimes.co.kr", "koreabizwire.com", "koreajoongangdaily.joins.com",
                  "www.koreaherald.com"):
            self.assertTrue(gs.is_korean_domain(d), d)

    def test_not_korean(self):
        for d in ("northkoreatimes.com", "joins.com", "chosun.com", "bbc.co.uk", "kr.com",
                  "mykoreaherald.com", "", "krone.at"):
            self.assertFalse(gs.is_korean_domain(d), d)

    def test_en_records_drops_korean_outlets(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("x.csv", "".join([row("bbc.co.uk", "", gid="1"), row("koreaherald.com", "", gid="2"),
                                          row("yna.co.kr", "", gid="3"), row("cnn.com", "", collection="2", gid="4")]))
        recs, st = gs.en_records(buf.getvalue())
        self.assertEqual([r["domain"] for r in recs], ["bbc.co.uk"])
        self.assertEqual((st["kept"], st["korean_excluded"], st["not_web"]), (1, 2, 1))


class KorFilterTest(unittest.TestCase):
    def test_source_lang(self):
        self.assertEqual(gs.source_lang("srclc:kor;eng:GT-KOR 1.0"), "kor")
        self.assertEqual(gs.source_lang("eng:x;srclc:KOR"), "kor")
        self.assertEqual(gs.source_lang(""), "")

    def test_ko_lines_keeps_only_kor_web(self):
        lines = [row(gid="1"), row(trans="srclc:jpn;eng:x", gid="2"), row(collection="2", gid="3"),
                 row(trans="", gid="4"), "short\trow\n", "\n"]
        recs, st = gs.ko_lines(lines)
        self.assertEqual([r["id"] for r in recs], ["1"])
        self.assertEqual(recs[0]["title"], "제목")
        self.assertEqual(set(recs[0]), {"id", "ts", "domain", "url", "title", "persons", "orgs",
                                        "places", "themes", "tone"})
        self.assertEqual((st["rows"], st["kept"], st["other_lang"], st["not_web"], st["malformed"]),
                         (5, 1, 2, 1, 1))


class ConsumeRawTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.raw = os.path.join(self.dir, "a.translation.gkg.csv.zip")
        make_zip(self.raw, [row(gid="1"), row(trans="srclc:fra;eng:x", gid="2")])
        with open(self.raw, "rb") as f:
            self.digest = hashlib.sha256(f.read()).hexdigest()
        self.manifest = os.path.join(self.dir, "raw_manifest.jsonl")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_hash_recorded_then_deleted(self):
        recs, _ = gs.consume_raw(self.raw, self.manifest, gs.ko_records_from_zip, {"stamp": "s1"})
        self.assertEqual(len(recs), 1)
        self.assertFalse(os.path.exists(self.raw))
        with open(self.manifest, encoding="utf-8") as f:
            entry = json.loads(f.readline())
        self.assertEqual((entry["stamp"], entry["sha256"], entry["raw_deleted"]), ("s1", self.digest, True))
        self.assertEqual(entry["kept"], 1)

    def test_raw_kept_if_manifest_write_fails(self):
        bad_manifest = os.path.join(self.dir, "no_such_dir", "m.jsonl")
        with self.assertRaises(OSError):
            gs.consume_raw(self.raw, bad_manifest, gs.ko_records_from_zip, {"stamp": "s1"})
        self.assertTrue(os.path.exists(self.raw))

    def test_raw_kept_if_processing_fails(self):
        def boom(path):
            raise ValueError("bad zip")
        with self.assertRaises(ValueError):
            gs.consume_raw(self.raw, self.manifest, boom, {"stamp": "s1"})
        self.assertTrue(os.path.exists(self.raw))
        self.assertFalse(os.path.exists(self.manifest))


class DoSlotFreshDirTest(unittest.TestCase):
    """A fresh clone has no data/gdelt_live/_raw: the ko slot must create it, not fail with 'error'."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_ko_slot_creates_raw_dir(self):
        from datetime import datetime
        from unittest import mock
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("x.csv", row(gid="1"))
        stream = gs.Stream("ko", os.path.join(self.dir, "live"))
        raw_dir = os.path.join(self.dir, "live", "_raw")
        self.assertFalse(os.path.exists(raw_dir))
        try:
            with mock.patch.object(gs.gd, "fetch", return_value=buf.getvalue()):
                r = gs.do_slot(stream, datetime(2026, 11, 29), "https://example.invalid/", raw_dir)
        finally:
            stream.close()
        self.assertEqual(r["status"], "ok", r.get("error"))
        self.assertTrue(os.path.isdir(raw_dir))
        self.assertEqual(os.listdir(raw_dir), [])            # zip hashed and deleted


class SlimReadableTest(unittest.TestCase):
    def test_iter_articles_reads_stream_output(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
        from trendpulse.gkg import iter_articles
        d = tempfile.mkdtemp()
        try:
            recs, _ = gs.ko_lines([row(gid="1"), row(gid="2", domain="hani.co.kr")])
            day = os.path.join(d, "slim", "2026-11-29")
            os.makedirs(day)
            gs.gd.write_atomic_gz(os.path.join(day, "0000.jsonl.gz"), recs)
            arts = list(iter_articles(root=d))
            self.assertEqual([a.domain for a in arts], ["fnnews.com", "hani.co.kr"])
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
