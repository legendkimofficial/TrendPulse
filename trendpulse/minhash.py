"""Near-duplicate headlines with MinHash + LSH (Mining of Massive Datasets, ch. 3).

The same story is often published several times with small edits (syndication, updated
headlines, aggregator feeds). Counting each copy inflates a keyword. ``near_duplicates``
groups headlines whose character 5-shingle sets have Jaccard similarity >= ``threshold``:

  1. shingles: character 5-grams of the normalized text, hashed with crc32 (stable across
     runs, unlike Python's salted ``hash()``)
  2. MinHash: ``n`` hash functions h(x) = (a*x + b) mod p; the signature keeps each minimum.
     P[min_h(A) == min_h(B)] = Jaccard(A, B)
  3. LSH banding: ``bands`` bands of ``n / bands`` rows; two headlines become a candidate pair
     when any band matches. With 16 x 4 the chance of becoming a candidate is
     1 - (1 - s^4)^16: 0.9998 at s = 0.8, 0.988 at s = 0.7, 0.64 at s = 0.5, 0.03 at s = 0.2
  4. every candidate pair is checked with the exact Jaccard, so LSH only saves comparisons;
     it never merges two headlines below the threshold

Short headlines lose similarity fast: one added word ("In Texas" -> "In West Texas") gives
0.76, a "BREAKING:" prefix 0.59, a different headline on the same story 0.63. A threshold
near 0.7 merges copies but keeps different articles about one event (both are real coverage).

Pure Python: fine for a few hundred headlines (a page or a feed). For GDELT-scale input
(~100k headlines/day) vectorize the signature step (numpy) or shard by day.
"""
from __future__ import annotations

import random
import re
import zlib
from collections import defaultdict

PRIME = (1 << 31) - 1          # a*x + b stays below 2^62 for x < 2^31
_NORM = re.compile(r"[^0-9a-z가-힣]+")


def normalize(text: str) -> str:
    return _NORM.sub(" ", (text or "").lower()).strip()


def shingles(text: str, k: int = 5) -> set[int]:
    t = normalize(text)
    if len(t) <= k:
        return {zlib.crc32(t.encode("utf-8")) % PRIME} if t else set()
    return {zlib.crc32(t[i:i + k].encode("utf-8")) % PRIME for i in range(len(t) - k + 1)}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a or b else 1.0


class MinHasher:
    def __init__(self, n: int = 64, seed: int = 7):
        rng = random.Random(seed)
        self.coef = [(rng.randrange(1, PRIME), rng.randrange(0, PRIME)) for _ in range(n)]

    def signature(self, sh: set[int]) -> tuple[int, ...]:
        if not sh:
            return tuple(PRIME for _ in self.coef)
        return tuple(min((a * x + b) % PRIME for x in sh) for a, b in self.coef)


def estimate(sig_a: tuple[int, ...], sig_b: tuple[int, ...]) -> float:
    """Jaccard estimate: the share of positions where the two signatures agree."""
    return sum(x == y for x, y in zip(sig_a, sig_b)) / len(sig_a)


def candidate_pairs(sigs: list[tuple[int, ...]], bands: int = 16) -> set[tuple[int, int]]:
    rows = len(sigs[0]) // bands if sigs else 0
    pairs: set[tuple[int, int]] = set()
    for band in range(bands):
        buckets: dict[tuple[int, ...], list[int]] = defaultdict(list)
        for i, sig in enumerate(sigs):
            buckets[sig[band * rows:(band + 1) * rows]].append(i)
        for members in buckets.values():
            for x in range(len(members)):
                for y in range(x + 1, len(members)):
                    pairs.add((members[x], members[y]))
    return pairs


def near_duplicates(texts: list[str], threshold: float = 0.8, n: int = 64, bands: int = 16) -> list[list[int]]:
    """Groups (lists of indexes, first index first) of texts that are near-duplicates of each
    other; texts without a duplicate are left out."""
    sh = [shingles(t) for t in texts]
    mh = MinHasher(n)
    sigs = [mh.signature(s) for s in sh]
    parent = list(range(len(texts)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in candidate_pairs(sigs, bands):
        if sh[i] and sh[j] and jaccard(sh[i], sh[j]) >= threshold:
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[max(ri, rj)] = min(ri, rj)
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(texts)):
        groups[find(i)].append(i)
    return sorted((g for g in groups.values() if len(g) > 1), key=lambda g: g[0])
