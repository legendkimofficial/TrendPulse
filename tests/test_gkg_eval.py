"""Step 12 evaluation helpers (trendpulse/gkg_eval.py) and the post-hoc rules file."""
import os
import sys
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timezone

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from trendpulse import gkg_eval as E  # noqa: E402

H, D = 3600, 86400
END = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc).timestamp()


def row(eid, cls, days_ago, gap=None, ko=("P:x",), outlets=10, disaster=False):
    return {"event_id": eid, "keys": [f"P:{eid.lower()}"], "surge_time": END - days_ago * D, "class": cls,
            "gap_hours": gap, "ko_keys": list(ko), "outlets": outlets, "disaster": disaster}


ROWS = [row("E0001", "0-6h", 10, 2.0, outlets=120, disaster=True),
        row("E0002", "6h-7d", 9, 30.0, outlets=60),
        row("E0003", "korea_first", 8, -5.0, outlets=25),
        row("E0004", "none_within_7d", 8, ko=(), outlets=5),
        row("E0005", "none_within_7d", 7.5, outlets=55, disaster=True),
        row("E0006", "none_within_7d", 2, ko=(), outlets=200),      # window still open
        row("E0007", "0-6h", 1, 1.0, outlets=3)]                  # window still open


class PosthocRulesTest(unittest.TestCase):
    def test_file_values(self):
        p = E.load_posthoc(os.path.join(ROOT, "rules", "live_rules_posthoc_v1.yaml"))
        self.assertEqual((p["thresholds"], p["default"], p["status"]), ([20, 50, 100], 50, "post_hoc"))
        with open(os.path.join(ROOT, "rules", "live_rules_posthoc_v1.yaml"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("첫 카드 71개 중 68개가 미보도", text)
        self.assertIn("none_within_7d: 68", text)

    def test_missing_values_refused(self):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            f.write("version: 1\n")
        try:
            with self.assertRaises(ValueError):
                E.load_posthoc(f.name)
        finally:
            os.remove(f.name)


class L2Test(unittest.TestCase):
    def test_closed_ratios_and_in_progress(self):
        t = E.l2_table(ROWS, END)
        self.assertEqual((t["events"], t["closed"], t["in_progress"]), (7, 5, 2))
        self.assertEqual(t["counts"], {"korea_first": 1, "0-6h": 1, "6h-7d": 1, "none_within_7d": 2})
        self.assertAlmostEqual(t["ratios"]["none_within_7d"], 0.4)
        self.assertAlmostEqual(sum(t["ratios"].values()), 1.0)
        self.assertEqual((t["covered"], t["delay_median_hours"], t["delay_median_hours_after_surge"]), (3, 2.0, 16.0))
        self.assertEqual(t["name_unmatched"], 1)                    # E0006 is open: counted apart
        self.assertEqual((t["in_progress_counts"]["0-6h"], t["in_progress_name_unmatched"]), (1, 1))

    def test_disaster_split_and_major(self):
        rep = E.l2_report(ROWS, END)
        self.assertEqual((rep["disaster"]["closed"], rep["other"]["closed"]), (2, 3))
        m = E.l2_major(ROWS, END, [20, 50, 100])
        self.assertTrue(m["50"]["post_hoc"])
        self.assertEqual([m[n]["all"]["closed"] for n in ("20", "50", "100")], [4, 3, 1])
        self.assertEqual(m["100"]["all"]["in_progress"], 1)

    def test_empty(self):
        t = E.l2_table([], END)
        self.assertEqual((t["closed"], t["ratios"]["0-6h"], t["delay_median_hours"]), (0, None, None))


class L4L7Test(unittest.TestCase):
    def test_l4_summary(self):
        pairs = [{"event_id": "E1", "occurred": END - 5 * D, "detection_delay_hours": 3.0, "korean_delay_hours": 10.0,
                  "korean_class": "6h-7d"},
                 {"event_id": "E2", "occurred": END - 4 * D, "detection_delay_hours": 5.0, "korean_delay_hours": None,
                  "korean_class": "none_within_7d"},
                 {"event_id": None, "occurred": END - H, "detection_delay_hours": None, "korean_delay_hours": None}]
        s = E.l4_summary(pairs, END)
        self.assertEqual((s["n_truth"], s["captured"], s["detection_delay_median_hours"]), (3, 2, 4.0))
        self.assertEqual((s["korean_covered"], s["korean_delay_median_hours"]), (1, 10.0))
        self.assertEqual(s["truth_within_48h_of_data_end"], 1)

    def test_bat_log_and_l7(self):
        log = ("===== start 2026-11-30 22:30:58.25 \n[en] ...\n===== end 2026-11-30 22:34:25.82 exit 0 \n"
               "===== start 2026-11-30 22:49:00.10 \n[lock] another update is running (lock x, 5 s old)\n"
               "===== end 2026-11-30 22:49:01.00 exit 3 \n===== start 2026-11-30 23:04:00.00 \n")
        runs = E.parse_bat_log(log)
        self.assertEqual([r["exit"] for r in runs], [0, 3, None])
        self.assertTrue(runs[1]["lock_busy"])

        def rep(at, cmd, last, fed, left, secs=100.0):
            return {"run_at_utc": at, "command": cmd, "seconds_total": secs, "cards": {"seconds": 50.0},
                    "streams": {s: {"slots_fed": fed, "slots_missing_404": 1 if s == "ko" else 0, "stopped": None,
                                    "backlog_slots_left": left, "state_bytes": 1000, "last_slot": last,
                                    "latest_on_server": last} for s in ("en", "ko")}}
        reports = [rep("2026-11-30T13:14:33Z", "python.exe gkg_live_update.py --init-start 2026-10-31 --no-cards",
                       "20261107000000", 672, 10),
                   rep("2026-11-30T13:45:00Z", "python.exe scripts\\gkg_live_update.py", "20261130134500", 1, 0, 120.0),
                   rep("2026-11-30T14:00:00Z", "python.exe scripts\\gkg_live_update.py", "20261130134500", 0, 0, 60.0)]
        s = E.l7_summary(reports, runs)
        self.assertEqual((s["runs"], s["regular_runs"], s["backfill_runs"]), (3, 2, 1))
        self.assertEqual(s["en"]["delay_minutes_median"], 2.0)       # 13:45:00 + 120 s - 13:45 slot
        self.assertEqual(s["en"]["delay_n"], 1)                      # the run that fed nothing has no delay
        self.assertEqual((s["ko"]["missing_404_total"], s["catch_up_ok"]), (3, True))
        self.assertEqual((s["regular_seconds_median"], s["regular_seconds_max"]), (90.0, 120.0))
        self.assertEqual(s["bat_runs"], {"runs": 3, "exit_counts": {"0": 1, "3": 1, "None": 1}, "lock_busy": 1,
                                         "unfinished": 1})


class MissingRecheckTest(unittest.TestCase):
    def test_late_slots_found(self):
        root = tempfile.mkdtemp()
        try:
            d = os.path.join(root, "2026-11-30")
            os.makedirs(d)
            for n in ("1230.missing", "1315.missing", "1200.jsonl.gz"):
                open(os.path.join(d, n), "w").close()
            asked = []

            def head(url):
                asked.append(url)
                return 200 if "123000" in url else 404
            r = E.recheck_missing(root, ".translation.gkg.csv.zip", ["2026-11-29", "2026-11-30"], head)
            self.assertEqual((r["checked"], r["now_available"], r["still_404"]),
                             (2, ["20261130123000"], ["20261130131500"]))
            self.assertTrue(asked[0].endswith("/20261130123000.translation.gkg.csv.zip"))
        finally:
            import shutil
            shutil.rmtree(root)


class JudgeTest(unittest.TestCase):
    def test_l1_sample_is_seeded_and_has_titles(self):
        s = END - 3 * D
        matches = {f"P:ko{i}": {"en": f"P:en{i % 5}", "method": "exact" if i % 2 else "word_set"} for i in range(80)}
        matches["P:nomatch"] = {"en": "P:not an event", "method": "exact"}
        surge = {f"P:en{i}": s for i in range(5)}
        en_idx = {f"P:en{i}": [(s + 60, "u1", [], [], "a.com", "en title a"), (s + 120, "u2", [], [], "b.com", "en title b"),
                               (s + 2 * D, "u3", [], [], "c.com", "too late")] for i in range(5)}
        ko_idx = {"P:ko1": [(s - 2 * D, "k0", [], [], "k.kr", "old ko"), (s + H, "k1", [], [], "k.kr", "ko title")]}
        a = E.l1_rows(matches, surge, en_idx, ko_idx, 20261130, 50)
        b = E.l1_rows(matches, surge, en_idx, ko_idx, 20261130, 50)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 50)
        self.assertNotIn("P:nomatch", {r["ko_key"] for r in a})
        r = next(x for x in a if x["ko_key"] == "P:ko1") if any(x["ko_key"] == "P:ko1" for x in a) else None
        self.assertEqual((a[0]["en_제목1"], a[0]["en_제목2"]), ("en title a", "en title b"))
        if r:
            self.assertEqual((r["ko_제목1"], r["ko_제목2"]), ("ko title", ""))
        self.assertTrue(all(x["판정(같음/다름)"] == "" and x["메모"] == "" for x in a))
        self.assertEqual(len(E.l1_rows(matches, surge, en_idx, ko_idx, 1, 500)), 80)

    def test_l3_sample_labels_and_link(self):
        rows = [row(f"E{i:04d}", "none_within_7d", 8 + i % 5, ko=(), outlets=10 if i % 3 else 80) for i in range(60)]
        rows.append(row("E9999", "none_within_7d", 1, outlets=500))          # open window: never sampled
        rows.append(row("E9998", "0-6h", 9, 1.0, outlets=500))               # covered: never sampled
        sample = E.l3_sample(rows, END, 50, 20261130)
        self.assertEqual(sample, E.l3_sample(rows, END, 50, 20261130))
        ids = [r["event_id"] for r, _ in sample]
        self.assertNotIn("E9999", ids)
        self.assertNotIn("E9998", ids)
        labels = [lab for _, lab in sample]
        n_all = sum(lab.startswith("전체") for lab in labels)
        n_major = sum("주요" in lab for lab in labels)
        self.assertEqual((n_all, n_major), (30, 20))
        self.assertTrue(all(r["outlets"] >= 50 for r, lab in sample if "주요" in lab))
        out = E.l3_rows(sample, {r["keys"][0]: {"term": "서울"} for r, _ in sample})
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(out[0]["네이버_뉴스_검색"]).query)
        self.assertEqual(q["query"], ['"서울"'])
        self.assertEqual(out[0]["판정(보도 있음/없음)"], "")

    def test_naver_period_kst(self):
        surge = datetime(2026, 11, 10, 20, 0, tzinfo=timezone.utc).timestamp()     # 11-11 05:00 KST
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(E.naver_news_url("x", surge)).query)
        self.assertEqual((q["ds"], q["de"]), (["2026.11.10"], ["2026.11.18"]))
        self.assertIn("p:from20261110to20261118", q["nso"][0])


if __name__ == "__main__":
    unittest.main()
