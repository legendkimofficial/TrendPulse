import importlib.util
import os
import unittest

_PATH = os.path.join(os.path.dirname(__file__), "..", "scripts", "l0_check.py")
_spec = importlib.util.spec_from_file_location("l0_check", _PATH)
l0 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(l0)


def row(date="20261129013000", source="fnnews.com", trans="", collection="1"):
    cols = [""] * 27
    cols[0], cols[1], cols[2], cols[3], cols[25] = "id", date, collection, source, trans
    return "\t".join(cols) + "\n"


class L0CheckTest(unittest.TestCase):
    def test_select_day_filters_stream_and_day(self):
        lines = [
            "10 AAA http://x/gdeltv2/20261129000000.gkg.csv.zip",
            "11 bbb http://x/gdeltv2/20261129000000.export.CSV.zip",
            "12 ccc http://x/gdeltv2/20261128234500.gkg.csv.zip",
            "13 ddd http://x/gdeltv2/20261129001500.translation.gkg.csv.zip",
            "broken line",
            "10 AAA http://x/gdeltv2/20261129000000.gkg.csv.zip",
        ]
        en = l0.select_day(lines, "20261129", "en")
        tr = l0.select_day(lines, "20261129", "translation")
        self.assertEqual(len(en), 1)
        self.assertTrue(en[0][2].endswith("/20261129000000.gkg.csv.zip"))
        self.assertEqual(en[0][1], "aaa")
        self.assertEqual(len(tr), 1)
        self.assertTrue(tr[0][2].endswith("20261129001500.translation.gkg.csv.zip"))

    def test_expected_slots(self):
        s = l0.expected_slots("20261129")
        self.assertEqual(len(s), 96)
        self.assertEqual(s[0], "20261129000000")
        self.assertEqual(s[-1], "20261129234500")

    def test_source_lang(self):
        self.assertEqual(l0.source_lang("srclc:kor;eng:GT-KOR 1.0"), "kor")
        self.assertEqual(l0.source_lang("srclc:fra;eng:Moses 2.1.1"), "fra")
        self.assertEqual(l0.source_lang(""), "")

    def test_scan_rows_counts_korean(self):
        lines = [
            row(trans="srclc:kor;eng:GT-KOR 1.0"),
            row(date="20261129234500", source="YNA.co.kr", trans="srclc:kor;eng:x"),
            row(trans="srclc:jpn;eng:x"),
            row(trans="srclc:kor;eng:x", collection="2"),
            "too\tfew\tcolumns\n",
            "\n",
        ]
        st = l0.scan_rows(lines, korean_only=True)
        self.assertEqual(st["rows"], 5)
        self.assertEqual(st["malformed"], 1)
        self.assertEqual(st["web"], 3)
        self.assertEqual(st["kor"], 3)
        self.assertEqual(st["kor_web"], 2)
        self.assertEqual(st["kor_sources"]["fnnews.com"], 2)
        self.assertEqual(st["kor_sources"]["yna.co.kr"], 1)
        self.assertEqual(dict(st["kor_hours"]), {"01": 2, "23": 1})

    def test_scan_rows_counts_listed_domains_exactly(self):
        lines = [row(source="KoreaHerald.com"), row(source="koreaherald.com"),
                 row(source="northkoreatimes.com"), row(source="koreatimes.co.kr")]
        st = l0.scan_rows(lines, korean_only=False, domains=l0.KOREAN_EN_DOMAINS)
        self.assertEqual(dict(st["domains"]), {"koreaherald.com": 2, "koreatimes.co.kr": 1})

    def test_scan_rows_english_skips_korean_counting(self):
        st = l0.scan_rows([row(trans="srclc:kor;eng:x")], korean_only=False)
        self.assertEqual((st["rows"], st["kor"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
