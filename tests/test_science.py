"""science-scope tests: science tokenizer profile, EurekAlert! / HuffPost SCIENCE loaders,
the download converter and dataset selection (tiny synthetic files, no download)."""
import gzip
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import create_app
from scripts.download_data import iter_json_array, slim, subjects
from tests.test_agent import make_articles
from trendpulse import data
from trendpulse.agent import system_prompt
from trendpulse.decaying import DecayingWindow
from trendpulse.ranking import burst_scores
from trendpulse.text import SCIENCE_DIGIT_TERMS, SCIENCE_STOPWORDS, phrases, tokenize


def sci_tok(t):
    return tokenize(t, SCIENCE_STOPWORDS, SCIENCE_DIGIT_TERMS)


class ScienceTokenizerTest(unittest.TestCase):
    def test_press_release_framing_words_removed(self):
        self.assertEqual(sci_tok("Study reveals novel protein linked to Alzheimer's risk"),
                         ["protein", "alzheimer", "risk"])
        self.assertEqual(sci_tok("Researchers identify key role of gut bacteria"), ["gut", "bacteria"])

    def test_topic_nouns_kept(self):
        self.assertEqual(sci_tok("Cancer, brain and climate"), ["cancer", "brain", "climate"])

    def test_digit_terms(self):
        self.assertEqual(sci_tok("H1N1 and H5N1 spread as CO2 rises; COVID-19 in 2020"),
                         ["h1n1", "h5n1", "spread", "co2", "rises", "covid"])
        self.assertEqual(tokenize("H1N1 spreads"), ["spreads"])        # news profile unchanged

    def test_default_profile_unchanged(self):
        self.assertEqual(tokenize("Study Finds Researchers Love Coffee"), ["study", "researchers", "love", "coffee"])

    def test_science_phrases(self):
        self.assertEqual(phrases("Scientists detect gravitational waves from neutron star merger",
                                 SCIENCE_STOPWORDS, SCIENCE_DIGIT_TERMS),
                         ["detect gravitational", "gravitational waves", "neutron star", "star merger"])
        # a removed framing word breaks the pair
        self.assertEqual(phrases("Black hole study reveals jets", SCIENCE_STOPWORDS), ["black hole"])


class VolumeNormalisedBurstTest(unittest.TestCase):
    def test_total_is_decayed_document_count(self):
        w = DecayingWindow(0.1, 0.5)
        for steps in (1, 1, 0, 3, 1):
            w.add(["x"], steps)
        exact = DecayingWindow(0.1)
        for steps in (1, 1, 0, 3, 1):
            exact.add(["x"], steps)
        self.assertAlmostEqual(w.total(), exact.score("x"))
        w._rebase()
        self.assertAlmostEqual(w.total(), exact.score("x"))

    def _weekly_stream(self, burst_word=None):
        """Per-day decay; 100 docs on weekdays, 3 on weekends; 'cancer' in 30% of docs.
        The last day (115) is a Thursday: the short window holds three busy days, while
        the v0.3 expectation averages in the quiet weekend."""
        cl = 1 - 0.5 ** (1 / 7)
        cs = 1 - 0.5 ** (1 / 1)
        long_w, short_w = DecayingWindow(cl, 0.5), DecayingWindow(cs, 0.5)
        for d in range(116):
            n = 3 if d % 7 in (5, 6) else 100
            for i in range(n):
                toks = ["cancer"] if i % 10 < 3 else [f"w{d}_{i}"]
                if burst_word and d == 115 and i < 6:
                    toks = toks + [burst_word]
                steps = 1 if i == 0 else 0
                long_w.add(toks, steps)
                short_w.add(toks, steps)
        return short_w, long_w

    def test_weekday_volume_no_longer_makes_frequent_words_burst(self):
        short_w, long_w = self._weekly_stream()
        old = [r["keyword"] for r in burst_scores(short_w, long_w, 3, 10)]
        new = [r["keyword"] for r in burst_scores(short_w, long_w, 3, 10, volume_norm=True)]
        self.assertIn("cancer", old)          # v0.3 formula: a busy Thursday looks like a burst
        self.assertNotIn("cancer", new)

    def test_real_burst_still_found(self):
        short_w, long_w = self._weekly_stream("ligo")
        new = [r["keyword"] for r in burst_scores(short_w, long_w, 3, 10, volume_norm=True)]
        self.assertEqual(new[0], "ligo")

    def test_steady_volume_matches_v03_formula(self):
        cl, cs = 0.01, 0.07
        long_w, short_w = DecayingWindow(cl, 0.5), DecayingWindow(cs, 0.5)
        for i in range(3000):
            toks = ["a"] if i % 4 else ["a", "b"]
            if i > 2950:
                toks = toks + ["b"]
            long_w.add(toks)
            short_w.add(toks)
        # ("a" is in every document: its excess is 0 up to float noise in either formula)
        old = [r for r in burst_scores(short_w, long_w, 1, 5) if r["excess"] > 0.01]
        new = [r for r in burst_scores(short_w, long_w, 1, 5, volume_norm=True) if r["excess"] > 0.01]
        self.assertEqual([r["keyword"] for r in new], ["b"])
        self.assertEqual([r["keyword"] for r in old], [r["keyword"] for r in new])
        for a, b in zip(old, new):
            self.assertAlmostEqual(a["excess"], b["excess"], delta=0.05)


class DownloadConverterTest(unittest.TestCase):
    def test_iter_json_array_streams_across_chunks(self):
        rows = [{"euid": str(i), "title": f"t{i} [x], {{y}}", "n": [1, 2, {"z": "]"}]} for i in range(50)]
        text = json.dumps(rows, indent=4)
        for chunk in (7, 64, 1 << 20):
            self.assertEqual(list(iter_json_array(io.StringIO(text), chunk)), rows)
        self.assertEqual(list(iter_json_array(io.StringIO("[]"))), [])
        with self.assertRaises(ValueError):
            list(iter_json_array(io.StringIO('[{"a": 1}, {"b"')))

    def test_subjects_and_slim(self):
        kw = "Stem cells/Life sciences/Cell biology/Cells/,Cancer cells/Life sciences/Cell biology/Cells/,Mars/Space sciences/Planetary science/"
        self.assertEqual(subjects(kw), ["Life sciences/Cell biology", "Space sciences/Planetary science"])
        self.assertEqual(subjects(None), [])
        r = slim({"euid": "9", "post_time": "2017-05-04T00:00:00", "title": " A ", "keywords": kw,
                  "eurekalert_link": "http://www.eurekalert.org/news-releases/9", "type": None})
        self.assertEqual((r["date"], r["title"], r["type"], r["link"]),
                         ("2017-05-04", "A", "", "https://www.eurekalert.org/news-releases/9"))


def _ea_row(euid, date, title, typ="Peer-Reviewed Publication", subj=("Space sciences/Astronomy",)):
    return {"euid": str(euid), "date": date, "title": title, "description": "d", "type": typ,
            "subjects": list(subj), "institution": "U", "journal": "",
            "link": f"https://www.eurekalert.org/news-releases/{euid}"}


class EurekAlertLoaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raw = Path(self.tmp.name) / "ea.jsonl.gz"
        rows = [
            _ea_row(30, "2016-02-11", "Gravitational waves detected"),
            _ea_row(10, "2016-02-11", "Black hole merger observed"),            # same day, lower id -> first
            _ea_row(11, "2016-02-11", "black hole  merger observed"),           # cross-posted -> dropped
            _ea_row(12, "2016-02-12", "Black hole merger observed"),            # other day -> kept
            _ea_row(13, "2016-02-12", "Lab receives $2M grant", typ="Grant and Award Announcement"),
            _ea_row(14, "1969-12-31", "Placeholder date"),
            _ea_row(15, "2016-02-12", ""),
            _ea_row(16, "2016-02-13", "Untyped release on comets", typ="", subj=()),
            _ea_row(17, "2016-02-14", "Stone monument at El Per&#250;-Waka&#39;", typ="Reports and Proceedings"),
        ]
        with gzip.open(self.raw, "wt", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def load(self):
        info = data.DATASETS["eurekalert"]
        return data._load(info, self.raw, Path(self.tmp.name) / "c.pkl", use_cache=False)

    def test_cleaning_rules_and_order(self):
        arts, rep = self.load()
        self.assertEqual([a.headline for a in arts], [
            "Black hole merger observed", "Gravitational waves detected",
            "Black hole merger observed", "Untyped release on comets", "Stone monument at El Perú-Waka'"])
        self.assertEqual([a.idx for a in arts], [0, 1, 2, 3, 4])
        self.assertEqual((rep["dropped_before_2001"], rep["dropped_non_research_type"],
                          rep["dropped_empty_headline"], rep["dropped_cross_posted"], rep["kept"]),
                         (1, 1, 1, 1, 5))
        self.assertNotIn("&#", arts[4].headline)        # entities decoded before tokenizing

    def test_fields(self):
        arts, _ = self.load()
        a = arts[1]
        self.assertEqual(a.category, "Astronomy")
        self.assertEqual(arts[3].category, "")
        self.assertEqual(a.tokens, ("gravitational", "waves", "detected"))
        self.assertIn("gravitational waves", a.phrases)
        self.assertTrue(a.link.startswith("https://www.eurekalert.org/"))


class HuffPostScienceLoaderTest(unittest.TestCase):
    def test_category_filter(self):
        with tempfile.TemporaryDirectory() as d:
            raw = Path(d) / "hp.json"
            rows = [{"date": "2014-11-12", "headline": "Philae Lands On Comet", "category": "SCIENCE", "link": "a"},
                    {"date": "2014-11-12", "headline": "Senate Votes", "category": "POLITICS", "link": "b"}]
            raw.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
            arts, rep = data._load(data.DATASETS["huffpost-science"], raw, Path(d) / "c.pkl", False)
            self.assertEqual([a.headline for a in arts], ["Philae Lands On Comet"])
            self.assertEqual(rep["dropped_other_category"], 1)
            full, _ = data._load(data.DATASETS["huffpost"], raw, Path(d) / "c2.pkl", False)
            self.assertEqual(len(full), 2)


class DatasetSelectionTest(unittest.TestCase):
    def test_default_and_env(self):
        with mock.patch.dict(os.environ, {"TRENDPULSE_DATASET": ""}):
            self.assertEqual(data.dataset_info().name, "eurekalert")
        with mock.patch.dict(os.environ, {"TRENDPULSE_DATASET": "huffpost-science"}):
            self.assertEqual(data.dataset_info().name, "huffpost-science")
        with self.assertRaises(ValueError):
            data.dataset_info("nope")

    def test_missing_file_names_the_download_command(self):
        with self.assertRaises(FileNotFoundError) as cm:
            data.load_stream(raw_path=Path("does/not/exist.gz"), dataset="eurekalert")
        self.assertIn("download_data.py", str(cm.exception))

    def test_app_uses_science_labels(self):
        app = create_app(make_articles(), start_date=None, dataset="eurekalert")
        page = app.test_client().get("/").get_data(as_text=True)
        self.assertIn("EurekAlert! 과학 보도자료", page)
        self.assertIn("2016-01 중력파·지카", page)
        self.assertNotIn("HuffPost", page)
        prompt = system_prompt(app.config["ENGINE"])
        self.assertIn("EurekAlert!", prompt)
        self.assertIn("반감기 7일", prompt)
        page = create_app(make_articles(), start_date=None, dataset="huffpost").test_client().get("/").get_data(as_text=True)
        self.assertIn("2016-01 미국 대선 경선", page)


if __name__ == "__main__":
    unittest.main()
