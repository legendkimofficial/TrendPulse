import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from trendpulse import gkg_match as M  # noqa: E402


class RulesTest(unittest.TestCase):
    def test_values_from_rules_file(self):
        r = M.load_rules()
        self.assertEqual((r["shingle_chars"], r["minhash_permutations"], r["similarity_min"]), (3, 128, 0.8))

    def test_reader_takes_only_the_named_block(self):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            f.write('other:\n  shingle_chars: 9\nname_matching:   # c\n  shingle_chars: 4   # x\n'
                    '  minhash_permutations: 64\n  similarity_min: 0.9\n  normalize: "a: b # c"\nnext:\n  x: 1\n')
        try:
            r = M.read_rule_block(f.name, "name_matching")
            self.assertEqual(r, {"shingle_chars": 4, "minhash_permutations": 64, "similarity_min": 0.9,
                                 "normalize": "a: b # c"})
        finally:
            os.remove(f.name)


class NormalizeTest(unittest.TestCase):
    def test_variants(self):
        self.assertEqual(M.normalize("Lee Jae-myung"), "leejaemyung")
        self.assertEqual(M.normalize("lee  jae myung"), "leejaemyung")
        self.assertEqual(M.normalize("Café Société"), "cafesociete")
        self.assertEqual(M.normalize("K-Pop, Inc."), "kpopinc")

    def test_minhash_estimate_close_to_jaccard(self):
        mh = M.MinHasher(128)
        a, b = M.shingles("internationalmonetaryfund", 3), M.shingles("internationalmonetaryfunds", 3)
        self.assertAlmostEqual(M.estimate(mh.signature(a), mh.signature(b)), M.jaccard(a, b), delta=0.1)

    def test_minhash_deterministic(self):
        s = M.shingles("samsungelectronics", 3)
        self.assertEqual(M.MinHasher(128).signature(s), M.MinHasher(128).signature(s))


class MatchTest(unittest.TestCase):
    def test_spelling_variants_exact(self):
        en = {"P:lee jae-myung": 50, "O:samsung electronics": 30, "L:seoul, soul-t'ukpyolsi, south korea": 9}
        ko = {"P:lee jae myung": 5, "P:Lee Jae-Myung": 1, "O:samsung-electronics": 3,
              "L:seoul, soul-t'ukpyolsi, south korea": 2}
        res = M.match_keys(ko, en)
        self.assertEqual(res["P:lee jae myung"], {"en": "P:lee jae-myung", "method": "exact", "similarity": 1.0})
        self.assertEqual(res["P:Lee Jae-Myung"]["en"], "P:lee jae-myung")
        self.assertEqual(res["O:samsung-electronics"]["en"], "O:samsung electronics")
        self.assertEqual(res["L:seoul, soul-t'ukpyolsi, south korea"]["method"], "exact")

    def test_near_variant_by_minhash(self):
        en = {"O:ministry of foreign affairs": 10, "O:ministry of foreign trade": 10}
        ko = {"O:ministry of foreign affair": 2}           # true Jaccard 0.955
        r = M.match_keys(ko, en)["O:ministry of foreign affair"]
        self.assertEqual((r["en"], r["method"]), ("O:ministry of foreign affairs", "minhash"))
        self.assertGreaterEqual(r["similarity"], 0.8)

    def test_romanization_variants_below_threshold_stay_unmatched(self):
        # documented limit of the registered rule: short romanized names differ by > 20% of shingles
        en = {"P:lee jae-myung": 9, "P:yoon suk-yeol": 9}
        res = M.match_keys({"P:lee jae-myoung": 1, "P:yoon seok-yeol": 1}, en)
        self.assertEqual({r["method"] for r in res.values()}, {"none"})

    def test_kind_must_match(self):
        res = M.match_keys({"P:samsung": 1, "L:jeju": 1}, {"O:samsung": 9, "P:jeju": 9})
        self.assertEqual(res["P:samsung"]["method"], "none")
        self.assertEqual(res["L:jeju"]["method"], "none")

    def test_below_threshold_not_matched(self):
        # true Jaccard of the shingle sets is well under 0.8
        res = M.match_keys({"P:lee jae myeong": 1}, {"P:lee jae-myung": 9, "P:lee jae-yong": 9})
        self.assertEqual(res["P:lee jae myeong"]["method"], "none")
        j = M.jaccard(M.shingles("leejaemyeong", 3), M.shingles("leejaemyung", 3))
        self.assertLess(j, 0.8)

    def test_exact_tie_prefers_more_articles(self):
        res = M.match_keys({"P:kim jong un": 1}, {"P:kim jong-un": 3, "P:kim jong un": 7})
        self.assertEqual(res["P:kim jong un"]["en"], "P:kim jong un")
        res = M.match_keys({"P:kimjongun": 1}, {"P:kim jong-un": 9, "P:kim jong un": 7})
        self.assertEqual(res["P:kimjongun"]["en"], "P:kim jong-un")

    def test_v11_false_positives_rejected(self):
        en = {"L:xiangdong, jiangxi, china": 9, "L:hyosan, kyongsang-namdo, south korea": 9,
              "O:national bank": 9, "O:di church": 9, "O:development study": 9, "O:revenue department": 9}
        ko = {"L:gangdong, jiangxi, china": 1, "L:geumosan, kyongsang-namdo, south korea": 1,
              "O:kb national bank": 1, "O:i church": 1, "O:development studio": 1, "O:venue department": 1}
        res = M.match_keys(ko, en)
        self.assertEqual({k: r["method"] for k, r in res.items()}, {k: "none" for k in ko})

    def test_v11_word_set_matches(self):
        en = {"O:budget committee on": 9, "O:ministry of justice": 9, "O:ministry of justice affairs": 9}
        ko = {"O:committee on budget": 1, "O:i ministry of justice": 1}
        res = M.match_keys(ko, en)
        self.assertEqual(res["O:i ministry of justice"]["en"], "O:ministry of justice")
        # true trigram Jaccard 0.765; passes the MinHash candidate gate (estimate 0.805, seed 20261130)
        self.assertEqual(res["O:committee on budget"]["en"], "O:budget committee on")
        self.assertEqual(res["O:committee on budget"]["method"], "minhash")

    def test_places_exact_only(self):
        res = M.match_keys({"L:seoul south korea": 1}, {"L:seoul, south korea": 9, "L:seoul, south koreas": 9})
        self.assertEqual(res["L:seoul south korea"]["method"], "exact")
        res = M.match_keys({"L:seoul south koreas": 1}, {"L:seoul, south korea": 9})
        self.assertEqual(res["L:seoul south koreas"]["method"], "none")

    def test_word_set(self):
        self.assertEqual(M.word_set("The Committee on Budgets and Finance"), {"committee", "budget", "finance"})
        self.assertEqual(M.word_set("i ministry of justice"), {"ministry", "justice"})
        self.assertEqual(M.word_set("kb bus"), {"kb", "bus"})            # 3-letter word keeps its s
        self.assertEqual(M.word_set("news"), {"new"})                    # rule applies to any word >= 4

    def test_empty_names(self):
        res = M.match_keys({"P:": 1, "P:-": 1}, {"P:": 1})
        self.assertEqual({r["method"] for r in res.values()}, {"none"})


if __name__ == "__main__":
    unittest.main()
