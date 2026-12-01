import gzip
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from trendpulse import gkg_truth as T  # noqa: E402
from trendpulse.gkg import iter_articles  # noqa: E402

_spec = importlib.util.spec_from_file_location("gkg_streams", os.path.join(ROOT, "scripts", "gkg_streams.py"))
gs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gs)

H = 3600
T0 = 1_800_000_000
EPI = (37.5, 141.0)                                          # off north-east Japan
NEAR = ["Sendai, Miyagi, Japan", 4, "JA", 38.27, 140.87]     # ~90 km from EPI
FAR = ["Osaka, Osaka, Japan", 4, "JA", 34.69, 135.50]        # ~580 km
QUAKE_THEMES = ["NATURAL_DISASTER_EARTHQUAKE", "CRISISLEX_T03_DEAD"]


def arts(n, themes, places, t=T0 + 2 * H):
    return [(t + i, f"https://x/{id(themes)}-{i}", themes, places) for i in range(n)]


def quake(**kw):
    g = {"id": "usgs:q1", "type": "earthquake", "time": T0, "lat": EPI[0], "lon": EPI[1]}
    g.update(kw)
    return g


def event(eid="E0001", surge=T0 + 3 * H, first_covered=T0 + 5 * H, cls="0-6h", keys=("L:sendai",)):
    return {"event_id": eid, "keys": list(keys), "surge_time": surge, "first_covered_time": first_covered,
            "class": cls}


class RulesTest(unittest.TestCase):
    def test_values(self):
        r = T.load_rules()
        self.assertEqual(r["prefixes"], ("NATURAL_DISASTER", "MANMADE_DISASTER"))
        self.assertEqual((r["share_min"], r["usgs_magnitude_min"], r["gdacs_alert_levels"]), (0.3, 6.0, ("orange", "red")))
        self.assertEqual((r["dedup_hours"], r["dedup_km"], r["radius_km_earthquake"], r["radius_km_other"]),
                         (1.0, 100.0, 300.0, 500.0))
        self.assertEqual((r["location_share_min"], r["disaster_theme_share_min"], r["max_hours"]), (0.3, 0.3, 48.0))


class ExclusionV13Test(unittest.TestCase):
    def test_drought_and_before_eval_start_excluded(self):
        r = T.load_rules()
        self.assertEqual(r["exclude_gdacs_types"], ("DR",))
        ev = [dict(quake(), id="usgs:a", source="usgs", time=T0),
              dict(quake(), id="usgs:b", source="usgs", time=T0 - 1),                       # before eval start
              {"id": "gdacs:DR:1", "source": "gdacs", "gdacs_type": "DR", "type": "drought", "time": T0 + H},
              {"id": "gdacs:TC:2", "source": "gdacs", "gdacs_type": "TC", "type": "tropical_cyclone", "time": T0},
              {"id": "gdacs:DR:3", "source": "gdacs", "gdacs_type": "DR", "type": "drought", "time": T0 - 99 * H}]
        kept, excluded = T.apply_exclusions(ev, T0, r)
        self.assertEqual([e["id"] for e in kept], ["usgs:a", "gdacs:TC:2"])              # start is inclusive
        self.assertEqual(excluded, [
            {"id": "usgs:b", "reason": "occurred before the evaluation range start"},
            {"id": "gdacs:DR:1", "reason": "gdacs type DR excluded"},
            {"id": "gdacs:DR:3", "reason": "gdacs type DR excluded"}])


class HaversineTest(unittest.TestCase):
    def test_known_distances(self):
        self.assertAlmostEqual(T.haversine_km(0, 0, 0, 1), 111.195, delta=0.01)       # 1 degree on the equator
        self.assertAlmostEqual(T.haversine_km(37.5665, 126.978, 35.1796, 129.0756), 325, delta=3)  # Seoul-Busan
        self.assertAlmostEqual(T.haversine_km(0, 179.5, 0, -179.5), 111.195, delta=0.01)  # across the date line
        self.assertEqual(T.haversine_km(10, 20, 10, 20), 0.0)
        self.assertAlmostEqual(T.haversine_km(90, 0, -90, 0), 3.14159265 * 6371.0088, delta=0.01)


class DisasterTest(unittest.TestCase):
    def test_share_threshold(self):
        r = T.load_rules()
        a = arts(3, QUAKE_THEMES, []) + arts(7, ["ECON_STOCKMARKET"], [])
        self.assertTrue(T.is_disaster_event(a, r))                                    # 3/10 = 0.30
        self.assertFalse(T.is_disaster_event(a[1:], r))                               # 2/9
        self.assertTrue(T.is_disaster_article(["MANMADE_DISASTER_IMPLIED"], r["prefixes"]))
        self.assertFalse(T.is_disaster_article(["TAX_DISEASE", "NATURAL_RESOURCES"], r["prefixes"]))
        self.assertFalse(T.is_disaster_event([], r))

    def test_posthoc_implied_theme_excluded(self):
        r = T.load_rules()
        self.assertEqual(r["exclude_themes"], ("MANMADE_DISASTER_IMPLIED",))
        self.assertFalse(T.is_disaster_article(["MANMADE_DISASTER_IMPLIED", "ECON_STOCKMARKET"], r["prefixes"],
                                               r["exclude_themes"]))
        self.assertTrue(T.is_disaster_article(["MANMADE_DISASTER_IMPLIED", "NATURAL_DISASTER_FLOOD"], r["prefixes"],
                                              r["exclude_themes"]))
        a = arts(5, ["MANMADE_DISASTER_IMPLIED"], []) + arts(5, ["ECON_STOCKMARKET"], [])
        self.assertFalse(T.is_disaster_event(a, r))                                   # 0/10 after exclusion
        self.assertEqual(T.disaster_share(a, r["prefixes"]), 0.5)                     # v1.3 behaviour without it
        with open(T.RULES_PATH, encoding="utf-8") as f:
            self.assertIn("POST-HOC change (2026-12-01", f.read())


class DedupTest(unittest.TestCase):
    def test_gdacs_earthquake_merged_only_when_close(self):
        usgs = [quake()]
        g = lambda i, **kw: dict({"id": f"gdacs:EQ:{i}", "type": "earthquake", "time": T0, "lat": EPI[0],  # noqa: E731
                                  "lon": EPI[1]}, **kw)
        gdacs = [g(1, time=T0 + 50 * 60, lat=EPI[0] + 0.5),                # 50 min, ~56 km -> same
                 g(2, time=T0 + 61 * 60),                                  # 61 min -> different
                 g(3, lat=EPI[0] + 1.0),                                   # ~111 km -> different
                 dict(g(4), id="gdacs:TC:4", type="tropical_cyclone")]     # not an earthquake
        events, merged = T.dedup(usgs, gdacs, 1, 100)
        self.assertEqual(merged, [{"gdacs": "gdacs:EQ:1", "usgs": "usgs:q1"}])
        self.assertEqual(sorted(e["id"] for e in events), ["gdacs:EQ:2", "gdacs:EQ:3", "gdacs:TC:4", "usgs:q1"])
        self.assertEqual(next(e for e in events if e["id"] == "usgs:q1")["gdacs_ids"], ["gdacs:EQ:1"])

    def test_normalize(self):
        usgs = T.normalize_usgs({"features": [
            {"id": "us1", "properties": {"mag": 6.4, "time": T0 * 1000, "title": "M 6.4"}, "geometry": {"coordinates": [141.0, 37.5, 10]}},
            {"id": "us2", "properties": {"mag": 5.9, "time": T0 * 1000}, "geometry": {"coordinates": [0, 0, 0]}}]}, 6.0)
        self.assertEqual([(u["id"], u["lat"], u["lon"], u["time"]) for u in usgs], [("usgs:us1", 37.5, 141.0, T0)])
        feats = [{"properties": {"eventtype": t, "eventid": i, "alertlevel": a, "fromdate": "2026-11-01T00:00:00",
                                 "todate": "2026-11-03T06:00:00", "name": "x"}, "geometry": {"coordinates": [80.2, 15.8]}}
                 for t, i, a in (("TC", 1, "Red"), ("TC", 1, "Red"), ("FL", 2, "Green"), ("DR", 3, "Orange"))]
        g = T.normalize_gdacs(feats, ("orange", "red"))
        self.assertEqual([(x["id"], x["type"], x["lat"]) for x in g],
                         [("gdacs:TC:1", "tropical_cyclone", 15.8), ("gdacs:DR:3", "drought", 15.8)])
        self.assertEqual(g[0]["time"], 1793491200.0)                                 # 2026-11-01T00:00:00Z


class MatchTest(unittest.TestCase):
    def setUp(self):
        self.r = T.load_rules()
        # 4 of 10 articles: disaster theme and a place ~90 km away -> both shares 0.4
        self.good = arts(4, QUAKE_THEMES, [NEAR]) + arts(6, ["ECON_STOCKMARKET"], [FAR], T0 + 3 * H)

    def match(self, gt, events, ea):
        return T.match_ground_truth([gt], events, ea, self.r)[0]

    def test_all_three_conditions(self):
        row = self.match(quake(), [event()], {"E0001": self.good})
        self.assertEqual((row["event_id"], row["detection_delay_hours"], row["korean_delay_hours"]), ("E0001", 3.0, 5.0))
        self.assertEqual(row["korean_class"], "0-6h")

    def test_location_missing(self):
        far = arts(4, QUAKE_THEMES, [FAR]) + arts(6, ["ECON_STOCKMARKET"], [FAR], T0 + 3 * H)
        self.assertIsNone(self.match(quake(), [event()], {"E0001": far})["event_id"])
        # Osaka is ~580 km: outside 300 km for an earthquake, still outside 500 km for a flood
        self.assertIsNone(self.match(quake(type="flood"), [event()], {"E0001": far})["event_id"])
        # a place 400 km away is inside R for a non-earthquake only
        mid = [["X", 4, "JA", EPI[0] + 3.6, EPI[1]]]
        a = arts(4, QUAKE_THEMES, mid) + arts(6, ["ECON_STOCKMARKET"], [], T0 + 3 * H)
        self.assertIsNone(self.match(quake(), [event()], {"E0001": a})["event_id"])
        self.assertEqual(self.match(quake(type="tropical_cyclone"), [event()], {"E0001": a})["event_id"], "E0001")

    def test_theme_missing(self):
        a = arts(2, QUAKE_THEMES, [NEAR]) + arts(8, ["ECON_STOCKMARKET"], [NEAR], T0 + 3 * H)   # 0.2 < 0.3
        self.assertIsNone(self.match(quake(), [event()], {"E0001": a})["event_id"])

    def test_time_missing(self):
        self.assertIsNone(self.match(quake(), [event(surge=T0 - 1)], {"E0001": self.good})["event_id"])
        self.assertIsNone(self.match(quake(), [event(surge=T0 + 48 * H + 1)], {"E0001": self.good})["event_id"])
        self.assertEqual(self.match(quake(), [event(surge=T0 + 48 * H)], {"E0001": self.good})["event_id"], "E0001")

    def test_old_slim_places_have_no_coordinates(self):
        old = [(T0 + i, f"u{i}", QUAKE_THEMES, [["Sendai, Miyagi, Japan", 4, "JA"]]) for i in range(10)]
        self.assertEqual(T.near_share(old, *EPI, 300), 0.0)

    def test_earliest_event_paired_others_listed(self):
        evs = [event("E0002", surge=T0 + 5 * H), event("E0001", surge=T0 + 5 * H), event("E0003", surge=T0 + 9 * H)]
        row = self.match(quake(), evs, {e: self.good for e in ("E0001", "E0002", "E0003")})
        self.assertEqual((row["event_id"], row["other_event_ids"]), ("E0001", ["E0002", "E0003"]))

    def test_korean_delay_none(self):
        row = self.match(quake(), [event(first_covered=None, cls="none_within_7d")], {"E0001": self.good})
        self.assertEqual((row["event_id"], row["korean_delay_hours"], row["korean_class"]), ("E0001", None, "none_within_7d"))


class SlimCoordsTest(unittest.TestCase):
    def test_split_places_geo(self):
        f = ("4#Sendai, Miyagi, Japan#JA#JA04#38.2667#140.867#-237;1#Japan#JA#JA#36#138#JA;"
             "4#Sendai, Miyagi, Japan#JA#JA04#38.2667#140.867#-237;3#Nowhere#US#USXX###;5#Bad#XX#XX#95#10#1")
        self.assertEqual(gs.split_places_geo(f), [
            ["Sendai, Miyagi, Japan", 4, "JA", 38.2667, 140.867], ["Japan", 1, "JA", 36.0, 138.0],
            ["Nowhere", 3, "US", None, None], ["Bad", 5, "XX", None, None]])
        self.assertEqual(T.place_coords(["a", 4, "JA", 1.5, 2.5]), (1.5, 2.5))
        self.assertIsNone(T.place_coords(["a", 4, "JA"]))
        self.assertIsNone(T.place_coords(["a", 4, "JA", None, None]))

    def test_new_and_old_slim_files_read_the_same_keys(self):
        cols = [""] * 27
        cols[0], cols[1], cols[2], cols[3], cols[4] = "1", "20261129000000", "1", "bbc.co.uk", "https://b/1"
        cols[9] = "4#Sendai, Miyagi, Japan#JA#JA04#38.2667#140.867#-237"
        cols[7] = "NATURAL_DISASTER_EARTHQUAKE;"
        line = "\t".join(cols) + "\n"
        new, _ = gs.en_lines([line])
        old = [dict(new[0], places=[p[:3] for p in new[0]["places"]])]
        d = tempfile.mkdtemp()
        try:
            keys = {}
            for name, recs in (("new", new), ("old", old)):
                day = os.path.join(d, name, "slim", "2026-11-29")
                os.makedirs(day)
                gs.gd.write_atomic_gz(os.path.join(day, "0000.jsonl.gz"), recs)
                keys[name] = [a.keys for a in iter_articles(root=os.path.join(d, name))]
            self.assertEqual(keys["new"], keys["old"])
            self.assertEqual(keys["new"], [("L:sendai, miyagi, japan",)])
            idx = T.index_slim_articles(os.path.join(d, "new"), None, None, ["L:sendai, miyagi, japan"])
            ts, url, themes, places, domain, title = idx["L:sendai, miyagi, japan"][0]
            self.assertEqual((url, themes, places[0][3:], domain), ("https://b/1", ["NATURAL_DISASTER_EARTHQUAKE"],
                                                                     [38.2667, 140.867], "bbc.co.uk"))
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
