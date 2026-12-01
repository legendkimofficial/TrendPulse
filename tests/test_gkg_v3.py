"""Post-hoc v3 scoring of the human-only sample L3h (trendpulse/gkg_v3.py)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from trendpulse import gkg_v3 as V  # noqa: E402

Y, N = V.COVERED, V.NOT_COVERED


class VerdictTest(unittest.TestCase):
    def test_class_verdict(self):
        self.assertEqual(V.verdict_class("none_within_7d"), N)
        for c in ("korea_first", "0-6h", "6h-7d"):
            self.assertEqual(V.verdict_class(c), Y)

    def test_v3_verdict(self):
        ok = {"status": "ok", "terms": ["크라쿠프 총기난사"]}
        self.assertEqual(V.verdict_v3(ok, {"status": "ok", "count": 1}), (Y, "ok"))
        self.assertEqual(V.verdict_v3(ok, {"status": "ok", "count": 0}), (N, "ok"))
        self.assertEqual(V.verdict_v3({"status": "invalid"}, None), (N, "llm_failed"))
        self.assertEqual(V.verdict_v3(ok, {"status": "check_failed"}), (V.NOT_CHECKED, "search_failed"))
        self.assertEqual(V.verdict_v3(ok, {"status": "ok", "count": 2}, min_articles=3), (N, "ok"))


class JudgmentTest(unittest.TestCase):
    def test_unsure_excluded_and_unknown_stops(self):
        col = "판정(보도 있음/없음)"
        rows = [{"사건_id": "E1", col: "보도 있음"}, {"사건_id": "E2", col: " 보도  없음 "}, {"사건_id": "E3", col: "애매"}]
        self.assertEqual(V.human_judgments(rows), ({"E1": Y, "E2": N}, ["E3"]))
        for bad in ("", "있음", "모름"):
            with self.assertRaises(ValueError):
                V.human_judgments([{"사건_id": "E9", col: bad}])


class ScoreTest(unittest.TestCase):
    def test_confusion_and_groups(self):
        rows = [{"label": "주요(N=50)", "human": Y, "v1": N, "v2": Y, "v3": Y},
                {"label": "주요(N=50)", "human": N, "v1": N, "v2": Y, "v3": N},
                {"label": "나머지", "human": Y, "v1": Y, "v2": N, "v3": V.NOT_CHECKED},
                {"label": "나머지", "human": N, "v1": N, "v2": N, "v3": Y}]
        s = V.score(rows)
        a = s["v3"]["all"]
        self.assertEqual((a["n"], a["not_checked"], a["tp"], a["fn"], a["fp"], a["tn"]), (3, 1, 1, 0, 1, 1))
        self.assertEqual((a["recall"], a["specificity"]), (1.0, 0.5))
        self.assertAlmostEqual(a["accuracy"], 2 / 3)
        m = s["v2"]["major"]
        self.assertEqual((m["tp"], m["fp"], m["recall"], m["specificity"], m["accuracy"]), (1, 1, 1.0, 0.0, 0.5))
        r = s["v1"]["rest"]
        self.assertEqual((r["n"], r["tp"], r["tn"], r["accuracy"]), (2, 1, 1, 1.0))
        self.assertIsNone(V.confusion([])["recall"])


if __name__ == "__main__":
    unittest.main()
