"""MinHash + LSH near-duplicate grouping, and its use in the site keywords panel."""
from __future__ import annotations

import itertools
import unittest

from trendpulse import minhash as m
from trendpulse.features.site_keywords import core as site
from tests.test_site import fake_fetcher

TITLES = [
    "Justice Antonin Scalia Dies At 79 In Texas",          # 0
    "Obama Weighs Options To Replace Justice Scalia",       # 1
    "justice antonin scalia dies at 79 in texas!",          # 2  copy (case, punctuation)
    "Justice Antonin Scalia Dies At 79 In West Texas",      # 3  copy with one word added (J = 0.76)
    "Obama Weighs Options To Replace Scalia On Court",      # 4  different headline, same story (J = 0.63)
    "Storm hits the east coast",                            # 5
]


class MinHashTest(unittest.TestCase):
    def test_signature_estimates_jaccard_and_is_stable(self):
        mh = m.MinHasher(256)
        for a, b in itertools.combinations(TITLES, 2):
            sa, sb = m.shingles(a), m.shingles(b)
            self.assertLess(abs(m.estimate(mh.signature(sa), mh.signature(sb)) - m.jaccard(sa, sb)), 0.1)
        self.assertEqual(m.MinHasher(64).signature(m.shingles(TITLES[0])),
                         m.MinHasher(64).signature(m.shingles(TITLES[0])))        # crc32, not hash()

    def test_groups_copies_but_not_different_headlines(self):
        self.assertEqual(m.near_duplicates(TITLES, threshold=0.7), [[0, 2, 3]])
        self.assertEqual(m.near_duplicates(TITLES, threshold=0.8), [[0, 2]])
        self.assertEqual(m.near_duplicates(["only one"]), [])
        self.assertEqual(m.near_duplicates([]), [])

    def test_lsh_never_merges_below_the_threshold(self):
        texts = [f"Senate vote number {i} on the budget bill today" for i in range(40)] + TITLES
        sh = [m.shingles(t) for t in texts]
        for g in m.near_duplicates(texts, threshold=0.9):
            for i, j in itertools.combinations(g, 2):
                # within a group every member is linked by >= threshold pairs; spot-check direct links
                self.assertTrue(any(m.jaccard(sh[i], sh[k]) >= 0.9 for k in g if k != i))


class SiteDedupTest(unittest.TestCase):
    def test_copies_in_a_feed_are_counted_once(self):
        items = "".join(f"<item><title>{t}</title><link>https://x.example/{i}</link></item>"
                        for i, t in enumerate(["Volcano erupts near the capital city"] * 3
                                              + ["Volcano erupts near the capital city - update"]
                                              + ["Senate passes the budget bill", "Senate budget talks continue"]))
        pages = {"https://news.example/rss.xml": (f"<rss><channel>{items}</channel></rss>".encode(), "application/rss+xml")}
        res = site.analyze("https://news.example/rss.xml", fetcher=fake_fetcher(pages))
        self.assertEqual(res["source"]["duplicates_removed"], 3)
        self.assertEqual(res["source"]["items"], 3)
        self.assertTrue(any("거의 같은 제목 3건" in w for w in res["warnings"]))
        volcano = [k for k in res["keywords"] if k["keyword"] in ("volcano", "volcano erupts")]
        self.assertTrue(volcano and volcano[0]["count"] == 1)


if __name__ == "__main__":
    unittest.main()
