"""Display-only card additions (trendpulse/gkg_card_view.py): headline, caution, related."""

import copy
import json
import os
import unittest

import app_gkg
from trendpulse import gkg_card_view as V

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def art(title, domain, url=None):
    return {"title": title, "domain": domain, "url": url or f"https://{domain}/{abs(hash(title))}", "utc": "2026-11-30T00:00:00Z"}


def card(cid, names, arts, cls="uncovered", t=1_796_000_000.0, llm_title=None):
    return {"card_id": cid, "names": [{"key": "P:" + n, "kind": "P", "kind_ko": "인물", "name": n} for n in names],
            "evidence": arts[:3], "sources": [{**a, "n": i + 1} for i, a in enumerate(arts)], "surge_time": t,
            "korean": {"class": cls, "status_ko": "미보도 추정" if cls == "uncovered" else "보도 추정"},
            "summary_llm": {"title": llm_title, "lines": [], "label": "LLM 요약"} if llm_title else None}


class HeadlineTest(unittest.TestCase):
    def test_llm_title_first(self):
        c = card("A", ["jo lloyd"], [art("Man arrested for murder", "a.co.uk")], llm_title="살해 용의자 체포")
        self.assertEqual(V.headline(c), {"text": "살해 용의자 체포", "source": "llm", "label": "LLM 요약"})

    def test_most_outlets_title_without_llm(self):
        arts = [art("Storm hits coast", "x.com"), art("Rain and wind | Site A", "a.com"),
                art("Rain and wind | Site B", "b.com"), art("Rain and wind", "c.com")]
        h = V.headline(card("A", ["pacifica"], arts))
        self.assertEqual((h["text"], h["source"], h["outlets"]), ("Rain and wind", "article", 3))

    def test_no_articles(self):
        self.assertIsNone(V.headline(card("A", ["x y"], [])))


class CautionTest(unittest.TestCase):
    def test_one_site_unrelated_titles(self):
        arts = [art(f"Unrelated story {i}", "aggregator.com") for i in range(4)]
        c = card("A", ["kilmar abrego garcia"], arts, llm_title="엉뚱한 요약")
        self.assertIn("aggregator.com", V.caution(c))
        d = V.decorate([c])[0]
        self.assertIsNone(d["headline"])                 # the LLM title summarises the same unrelated titles

    def test_syndicated_title_is_not_warned(self):
        arts = [art("Macy's Parade Postponed", "iheart.com", f"https://s{i}.iheart.com/x") for i in range(4)]
        self.assertIsNone(V.caution(card("A", ["megan hilty"], arts)))

    def test_name_in_a_title_is_not_warned(self):
        arts = [art("Abrego Garcia arrives in Spain", "one.com"), art("Other", "one.com"), art("More", "one.com")]
        self.assertIsNone(V.caution(card("A", ["abrego garcia"], arts)))


class RelatedTest(unittest.TestCase):
    def test_name_contained_and_close_in_time(self):
        a = card("A", ["kilmar abrego garcia"], [art("t1", "a.com")])
        b = card("B", ["abrego garcia"], [art("t2", "b.com")], cls="covered", t=a["surge_time"] + 5 * 3600)
        rel = V.related([a, b])
        self.assertEqual([r["card_id"] for r in rel["A"]], ["B"])
        self.assertEqual(rel["B"][0]["class"], "uncovered")

    def test_far_apart_or_one_word_not_related(self):
        a = card("A", ["kilmar abrego garcia"], [art("t1", "a.com")])
        b = card("B", ["abrego garcia"], [art("t2", "b.com")], t=a["surge_time"] + 100 * 3600)
        c = card("C", ["garcia"], [art("t3", "c.com")])
        self.assertEqual(V.related([a, b, c]), {})

    def test_shared_article_url(self):
        shared = art("Murder suspect arrested", "n.co.uk", "https://n.co.uk/1")
        a = card("A", ["jo lloyd"], [shared])
        b = card("B", ["forhad hussain"], [art("x", "m.co.uk"), shared])
        self.assertEqual(V.related([a, b])["B"][0]["name"], "jo lloyd")


class FrozenCardsTest(unittest.TestCase):
    """The committed snapshot: decoration adds fields only; counts and classes stay as the rules gave them."""

    def setUp(self):
        with open(os.path.join(ROOT, "data", "frozen", "cards.json"), encoding="utf-8") as f:
            self.cards = json.load(f)["cards"]

    def test_input_not_modified_and_classes_kept(self):
        before = copy.deepcopy(self.cards)
        out = V.decorate(self.cards)
        self.assertEqual(self.cards, before)
        self.assertEqual(len(out), len(before))
        self.assertEqual([c["korean"] for c in out], [c["korean"] for c in before])
        self.assertGreaterEqual(sum(c["headline"] is not None for c in out), 60)

    def test_known_pair_and_caution(self):
        out = {c["names"][0]["name"]: c for c in V.decorate(self.cards)}
        k = out["kilmar abrego garcia"]
        self.assertTrue(k["caution"])
        self.assertIn("abrego garcia", [r["name"] for r in k["related"]])

    def test_api_serves_decorated_cards_with_same_counts(self):
        c = app_gkg.create_live_app(frozen=True).test_client()
        d = c.get("/api/live/cards?filter=all").get_json()
        self.assertEqual((d["total"], d["uncovered"]), (66, 15))
        self.assertTrue(all("headline" in x and "related" in x and "caution" in x for x in d["cards"]))
        self.assertEqual(len(c.get("/api/live/cards").get_json()["cards"]), 6)


if __name__ == "__main__":
    unittest.main()
