import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from trendpulse import gkg_gap as G  # noqa: E402

H, D = 3600, 86400
T0 = 1_800_000_000 - 1_800_000_000 % 900          # a slot boundary


def slots(start, end):
    """every 15-min slot in [start, end) as 'ko has data'."""
    return list(range(int(start), int(end), 900))


def ev(key, t, kind="first"):
    return {"t": t, "key": key, "kind": kind}


def urls(prefix, n, ts):
    return [(ts + i * 60, f"https://x/{prefix}{i}") for i in range(n)]


class RulesTest(unittest.TestCase):
    def test_reads_numbers_and_checks_texts(self):
        r = G.load_rules()
        self.assertEqual((r["time_window_hours"], r["jaccard_min"], r["url_window_hours"], r["if_b_below"]),
                         (6.0, 0.3, 24.0, 0.5))

    def test_changed_formula_is_refused(self):
        with open(G.RULES_PATH, encoding="utf-8") as f:
            src = f.read()
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "r.yaml")
            with open(p, "w", encoding="utf-8") as f:
                f.write(src.replace("max(2, 2 * b)", "max(3, 2 * b)"))
            with self.assertRaises(ValueError):
                G.load_rules(p)
            with open(p, "w", encoding="utf-8") as f:
                f.write(src.replace('rule: "0 <= gap <= 6h"', 'rule: "0 <= gap < 6h"'))
            with self.assertRaises(ValueError):
                G.load_rules(p)
        finally:
            shutil.rmtree(d)


class EventV12Test(unittest.TestCase):
    def test_event_articles_each_key_window_one_per_url(self):
        surge = {"P:a": T0, "O:b": T0 + 5 * H}
        arts = {"P:a": [(T0 - 60, "u0", "x"), (T0 + H, "u1", "x"), (T0 + 24 * H, "u2", "x"), (T0 + 25 * H, "u3", "x")],
                "O:b": [(T0 + H, "u4", "y"), (T0 + 6 * H, "u1", "y"), (T0 + 29 * H, "u5", "y")]}
        got = G.event_articles(["O:b", "P:a"], surge, arts, 24)
        # a: u1, u2 (u0 before S_a, u3 after +24h); b: u1 dup dropped, u5 at +24h of S_b kept, u4 before S_b
        self.assertEqual([a[1] for a in got], ["u1", "u2", "u5"])
        self.assertEqual(got[0][2], "x")                                    # extra fields kept

    def test_summarize_counts_name_unmatched(self):
        rows = [{"class": "0-6h", "ko_keys": ["P:k"]}, {"class": "none_within_7d", "ko_keys": []},
                {"class": "none_within_7d", "ko_keys": ["P:z"]}]
        s = G.summarize(rows)
        self.assertEqual((s["events"], s["0-6h"], s["none_within_7d"], s["name_unmatched"]), (3, 1, 2, 1))


class ClassifyTest(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(G.classify(-1), "korea_first")
        self.assertEqual(G.classify(0), "0-6h")
        self.assertEqual(G.classify(6 * H), "0-6h")
        self.assertEqual(G.classify(6 * H + 1), "6h-7d")
        self.assertEqual(G.classify(7 * D), "6h-7d")
        self.assertEqual(G.classify(None), "none_within_7d")


class GapTest(unittest.TestCase):
    def setUp(self):
        self.rules = G.load_rules()

    def test_four_classes(self):
        # four unrelated keys, 3 days apart, no shared URLs; ko has data everywhere
        S = [T0 + i * 3 * D for i in range(4)]
        en = {f"P:k{i}": urls(f"en{i}-", 5, S[i]) for i in range(4)}
        new_events = [ev(f"P:k{i}", S[i]) for i in range(4)] + [ev("P:k0", S[0] + 9 * H, "re-entry")]
        ko = {
            "P:ko0": [(S[0] - 5 * H, "https://k/a")],                       # before surge -> korea_first
            "P:ko1": [(S[1] + 2 * H, "https://k/b")],                        # +2h -> 0-6h
            "P:ko2": [(S[2] + 30 * H, "https://k/c")],                       # +30h -> 6h-7d
            "P:ko3": [(S[3] + 8 * D, "https://k/d")],                        # after the window -> none
        }
        matches = {f"P:ko{i}": {"en": f"P:k{i}"} for i in range(4)}
        rows = G.compute_gaps(new_events, en, ko, matches, slots(T0 - 10 * D, T0 + 30 * D), self.rules)
        self.assertEqual([r["class"] for r in rows], ["korea_first", "0-6h", "6h-7d", "none_within_7d"])
        self.assertEqual([r["gap_hours"] for r in rows], [-5.0, 2.0, 30.0, None])
        self.assertEqual([r["keys"] for r in rows], [[f"P:k{i}"] for i in range(4)])
        self.assertEqual(rows[0]["ko_keys"], ["P:ko0"])
        self.assertEqual(rows[0]["surge_time"], S[0])                    # re-entry does not move it

    def test_baseline_level_not_counted(self):
        S = T0 + 10 * D
        # 3 Korean articles every day before the surge -> b = 3, threshold max(2, 6) = 6
        base = [(S - 8 * D + j * D + 3600 * h, f"https://k/base{j}-{h}") for j in range(7) for h in range(3)]
        usual = [(S + 1 * D + 3600 * h, f"https://k/usual{h}") for h in range(4)]          # 4 < 6
        burst = [(S + 3 * D + 1800 + 600 * h, f"https://k/burst{h}") for h in range(6)]   # 6 >= 6
        cov = G.coverage(S, [t for t, _ in base + usual + burst], slots(S - 9 * D, S + 8 * D), self.rules)
        self.assertEqual((cov["baseline_b"], cov["baseline_data_days"], cov["threshold"]), (3.0, 7, 6.0))
        self.assertEqual(cov["bin_counts"][2], 4)
        self.assertEqual(cov["first_covered_time"], S + 3 * D + 1800)
        self.assertEqual(cov["class"], "6h-7d")

    def test_baseline_low_one_article_counts(self):
        S = T0 + 10 * D
        base = [(S - 7 * D + 100, "u0"), (S - 4 * D + 100, "u1")]           # 2 articles / 7 days -> b < 0.5
        cov = G.coverage(S, [t for t, _ in base] + [S + 3 * H], slots(S - 9 * D, S + 8 * D), self.rules)
        self.assertAlmostEqual(cov["baseline_b"], 2 / 7)
        self.assertEqual((cov["threshold"], cov["class"]), (1, "0-6h"))

    def test_baseline_only_days_with_data(self):
        S = T0 + 10 * D
        # ko data only on the last 2 baseline days (e.g. backfill started then), 2 articles each
        data = slots(S - 3 * D, S + 8 * D)
        base = [S - 3 * D + 100, S - 3 * D + 200, S - 2 * D + 100, S - 2 * D + 200]
        cov = G.coverage(S, base + [S + 2 * H, S + 2 * H + 1, S + 2 * H + 2], data, self.rules)
        self.assertEqual((cov["baseline_b"], cov["baseline_data_days"], cov["threshold"]), (2.0, 2, 4.0))
        self.assertEqual(cov["class"], "none_within_7d")                     # 3 < 4
        cov = G.coverage(S, [S + 2 * H], slots(S + 0, S + 8 * D), self.rules)
        self.assertEqual((cov["baseline_b"], cov["baseline_data_days"], cov["class"]), (0.0, 0, "0-6h"))

    def test_unmatched_event_is_none(self):
        rows = G.compute_gaps([ev("P:x", T0)], {"P:x": urls("x", 3, T0)}, {}, {}, [], self.rules)
        self.assertEqual((rows[0]["class"], rows[0]["ko_keys"]), ("none_within_7d", []))


class GroupingTest(unittest.TestCase):
    def setUp(self):
        self.rules = G.load_rules()

    def test_union_find(self):
        sh = lambda t, n=10: [(t + 60 * i, f"https://e/s{i}") for i in range(n)]  # noqa: E731
        surge = {"P:a": T0, "O:b": T0 + 5 * H, "P:e": T0 + 1 * H, "L:c": T0 + 9 * H, "P:d": T0 + 20 * H}
        en = {
            "P:a": sh(T0 + 6 * H),                                         # inside a's and b's 24h windows
            "O:b": sh(T0 + 6 * H, 6) + [(T0 + 7 * H, "https://e/b1")],     # Jaccard with a: 6/11 >= 0.3
            "P:e": [(T0 + 2 * H, "https://e/other")],                      # within 6h of a, Jaccard 0
            "L:c": sh(T0 + 9 * H, 2) + [(T0 + 9 * H + i, f"https://e/c{i}") for i in range(8)],  # 2/16 < 0.3
            "P:d": sh(T0 + 20 * H),                                        # same URLs as a but 15h after b
        }
        self.assertEqual(G.group_events(surge, en, self.rules), [["P:a", "O:b"], ["P:e"], ["L:c"], ["P:d"]])

    def test_transitive_and_time_limit(self):
        u = lambda p, n, t: [(t + i, f"https://e/{p}{i}") for i in range(n)]  # noqa: E731
        en = {"P:a": u("x", 10, T0), "P:b": u("x", 10, T0 + 5 * H), "P:c": u("x", 10, T0 + 10 * H)}
        # a-b 5h apart and b-c 5h apart share URL ids but the URLs must fall inside each key's own 24h window
        en["P:a"] = u("x", 10, T0 + 11 * H)
        en["P:b"] = u("x", 10, T0 + 11 * H)
        en["P:c"] = u("x", 10, T0 + 11 * H)
        surge = {"P:a": T0, "P:b": T0 + 5 * H, "P:c": T0 + 10 * H}
        self.assertEqual(G.group_events(surge, en, self.rules), [["P:a", "P:b", "P:c"]])  # a-c 10h, linked via b
        surge["P:c"] = T0 + 11 * H + 1                                     # b-c 6h + 1s apart
        groups = G.group_events(surge, en, self.rules)
        self.assertEqual(groups, [["P:a", "P:b"], ["P:c"]])

    def test_event_merges_ko_articles_once(self):
        shared = [(T0 + 2 * H + 60 * i, f"https://e/s{i}") for i in range(5)]   # after both surge times
        en = {"P:a": shared, "O:b": shared}
        ko = {"P:ka": [(T0 + 2 * H, "https://k/1")], "O:kb": [(T0 + 2 * H, "https://k/1"), (T0 + 3 * H, "https://k/2")]}
        matches = {"P:ka": {"en": "P:a"}, "O:kb": {"en": "O:b"}}
        rows = G.compute_gaps([ev("P:a", T0), ev("O:b", T0 + H)], en, ko, matches, slots(T0, T0 + 8 * D))
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["keys"], r["ko_keys"], r["surge_time"]), (["P:a", "O:b"], ["O:kb", "P:ka"], T0))
        self.assertEqual(sum(r["bin_counts"]), 2)                           # https://k/1 counted once
        self.assertEqual((r["gap_hours"], r["class"]), (2.0, "0-6h"))


if __name__ == "__main__":
    unittest.main()
