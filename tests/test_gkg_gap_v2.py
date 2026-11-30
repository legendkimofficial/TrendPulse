"""Post-hoc v2 coverage (trendpulse/gkg_gap_v2.py) on made-up articles."""
import math
import os
import sys
import unittest
from collections import Counter

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from trendpulse import gkg_gap, gkg_gap_v2 as V  # noqa: E402

H, D = 3600, 86400
S = 1_795_000_000 - 1_795_000_000 % 900
RULES = V.load_rules()
KYIV = ["Kyiv, Kyyiv, Misto, Ukraine", 4, "UP", 50.4333, 30.5167]
BROVARY = ["Brovary, Kyyivs'ka Oblast', Ukraine", 4, "UP", 50.5114, 30.7903]        # about 21 km from Kyiv
LVIV = ["Lviv, L'vivs'ka Oblast', Ukraine", 4, "UP", 49.8383, 24.0232]               # about 470 km
TEXAS = ["Texas, United States", 2, "US", 31.1, -97.6]
UKRAINE = ["Ukraine", 1, "UP", 49.0, 32.0]
JAPAN = ["Japan", 1, "JA", 36.0, 138.0]


def en(themes, places, i=0):
    return (S + i * 60, f"https://e/{i}", list(themes), [list(p) for p in places], "e.com", "t")


def ko(t, themes, places, keys=("P:x",), url=None):
    return (t, url or f"https://k/{t}/{len(themes)}/{len(places)}", tuple(themes), [list(p) for p in places], tuple(keys))


DF = Counter({"COMMON": 900, "MISSILE": 20, "AIR_DEFENSE": 10, "EVACUATION": 15, "STORM": 30, "FLOOD": 25,
              "RARE1": 1, "RARE2": 2, "TAX_FNCACT": 950})
N = 1000


class RulesTest(unittest.TestCase):
    def test_values_from_file(self):
        self.assertEqual(RULES, {"n_places": 3, "n_themes": 5, "city_km": 50.0, "themes_min": 2,
                                 "themes_min_country_only": 3, "idf_range": ("2026-10-31", "2026-11-29")})


class SignatureTest(unittest.TestCase):
    def test_places_themes_and_tfidf(self):
        arts = [en(["COMMON", "MISSILE", "AIR_DEFENSE"], [KYIV, UKRAINE], 0),
                en(["COMMON", "MISSILE", "EVACUATION"], [KYIV, UKRAINE, TEXAS], 1),
                en(["COMMON", "MISSILE", "AIR_DEFENSE", "TAX_FNCACT"], [KYIV, KYIV, TEXAS], 2),
                en(["COMMON", "RARE1"], [JAPAN], 3)]
        sig = V.signature(arts, DF, N, RULES)
        self.assertEqual([(p["kind"], p["articles"]) for p in sig["places"]],
                         [("city", 3), ("country", 2), ("state", 2)])      # Kyiv counted once per article
        self.assertEqual(sig["places"][1]["id"], "UP")
        self.assertFalse(sig["country_only"])
        names = [t["theme"] for t in sig["themes"]]
        self.assertEqual(len(names), 5)
        self.assertEqual(names[0], "MISSILE")                       # tf 0.75 * ln(1000/20)
        self.assertAlmostEqual(sig["themes"][0]["score"], 0.75 * math.log(1000 / 20))
        self.assertEqual(names[-1], "COMMON")                       # tf 1 but idf ln(1000/900): last of the 5
        self.assertNotIn("TAX_FNCACT", names)                       # tf 0.25, idf ln(1000/950): 6th
        new = V.signature([en(["NEVER_SEEN"], [UKRAINE])], DF, N, RULES)
        self.assertAlmostEqual(new["themes"][0]["score"], math.log(1000))   # df 0 counts as 1

    def test_city_without_coordinates_not_used(self):
        sig = V.signature([en(["MISSILE"], [["Somewhere, X", 4, "XX"]])], DF, N, RULES)
        self.assertEqual(sig["places"], [])
        self.assertFalse(V.article_matches(sig, ["MISSILE"], [KYIV], RULES))


class MatchTest(unittest.TestCase):
    def sig(self, places, themes=("MISSILE", "AIR_DEFENSE", "EVACUATION", "RARE1", "RARE2")):
        return {"places": places, "themes": [{"theme": t, "score": 1.0} for t in themes],
                "country_only": all(p["kind"] == "country" for p in places)}

    def test_city_signature(self):
        sig = self.sig([{"kind": "city", "id": "4|kyiv|UP", "lat": 50.4333, "lon": 30.5167}])
        self.assertTrue(V.article_matches(sig, ["MISSILE", "AIR_DEFENSE"], [BROVARY], RULES))      # 21 km
        self.assertFalse(V.article_matches(sig, ["MISSILE", "AIR_DEFENSE"], [LVIV], RULES))        # 470 km
        self.assertFalse(V.article_matches(sig, ["MISSILE", "AIR_DEFENSE"], [UKRAINE], RULES))     # country only
        self.assertFalse(V.article_matches(sig, ["MISSILE"], [KYIV], RULES))                       # 1 theme

    def test_state_signature(self):
        sig = self.sig([{"kind": "state", "id": "texas, united states|US", "lat": None, "lon": None}])
        self.assertTrue(V.article_matches(sig, ["STORM_X", "MISSILE", "RARE2"], [TEXAS], RULES))
        self.assertTrue(V.article_matches(sig, ["MISSILE", "RARE2"], [["texas,  United States", 2, "US"]], RULES))
        self.assertFalse(V.article_matches(sig, ["MISSILE", "RARE2"], [["Texas, United States", 2, "MX"]], RULES))
        self.assertFalse(V.article_matches(sig, ["MISSILE", "RARE2"], [["Houston, Texas, United States", 3, "US",
                                                                         29.76, -95.37]], RULES))

    def test_country_only_signature_needs_three_themes(self):
        sig = self.sig([{"kind": "country", "id": "UP", "lat": None, "lon": None}])
        self.assertTrue(sig["country_only"])
        self.assertFalse(V.article_matches(sig, ["MISSILE", "AIR_DEFENSE"], [UKRAINE], RULES))
        self.assertTrue(V.article_matches(sig, ["MISSILE", "AIR_DEFENSE", "EVACUATION"], [UKRAINE], RULES))
        self.assertTrue(V.article_matches(sig, ["MISSILE", "AIR_DEFENSE", "EVACUATION"], [LVIV], RULES))  # any place in UP
        self.assertFalse(V.article_matches(sig, ["MISSILE", "AIR_DEFENSE", "EVACUATION"], [JAPAN], RULES))
        mixed = self.sig([{"kind": "country", "id": "UP", "lat": None, "lon": None},
                          {"kind": "state", "id": "texas, united states|US", "lat": None, "lon": None}])
        self.assertFalse(mixed["country_only"])
        self.assertTrue(V.article_matches(mixed, ["MISSILE", "AIR_DEFENSE"], [UKRAINE], RULES))     # 2 themes enough

    def test_union_with_v1_and_coverage(self):
        sig = self.sig([{"kind": "city", "id": "4|kyiv|UP", "lat": 50.4333, "lon": 30.5167}])
        arts = [ko(S - 10 * D, ["MISSILE", "AIR_DEFENSE"], [KYIV]),                  # before the interval
                ko(S + 2 * H, ["MISSILE", "AIR_DEFENSE"], [KYIV], url="https://k/a"),     # v2 match
                ko(S + 2 * H, ["MISSILE", "AIR_DEFENSE"], [KYIV], url="https://k/a"),     # same URL again
                ko(S + 3 * H, ["OTHER"], [], keys=("P:named",)),                          # v1 name match
                ko(S + 4 * H, ["OTHER"], [KYIV]),                                         # no
                ko(S + 8 * D, ["MISSILE", "AIR_DEFENSE"], [KYIV])]                        # after the window
        times, info = V.korean_times(sig, S, arts, ["P:named"], RULES, [a[0] for a in arts])
        self.assertEqual(sorted(times), [S + 2 * H, S + 3 * H])
        self.assertEqual(info, {"matched": 2, "by_v2_rule": 1, "by_v1_names": 1,
                                "window_by_v2_rule": 1, "window_by_v1_names": 1})
        rules = gkg_gap.load_rules()
        slots = [int(S - 9 * D + i * 900) for i in range(17 * 96)]
        cov = gkg_gap.coverage(S, times, slots, rules)
        self.assertEqual((cov["class"], cov["gap_seconds"]), ("0-6h", 2 * H))
        none, _ = V.korean_times(sig, S, arts[4:5], [], RULES)
        self.assertEqual(gkg_gap.coverage(S, none, slots, rules)["class"], "none_within_7d")


if __name__ == "__main__":
    unittest.main()
