"""Name matching: ko engine keys -> en engine keys (rules/live_rules_v1.yaml, name_matching).

Rule values (shingle_chars, minhash_permutations, similarity_min) are read from the rules file.

  1. Same kind only: a key is "P:<name>", "O:<name>" or "L:<name>"; P matches only P, etc.
  2. normalize(name): NFKD, accents dropped, lower-case, only letters and digits kept
     ("Lee Jae-myung" -> "leejaemyung").
  3. Exact: a ko key whose normalized name equals an en key's normalized name of the same kind.
     If several en keys normalize to the same name, the one with the most articles wins
     (ties: alphabetical).
  4. Places (L): nothing more (place_rule "exact").
     Persons / organizations (P, O): MinHash only proposes candidates; a candidate is accepted
     only if word_set(ko name) == word_set(en name) (rules v1.1: words shorter than
     word_min_chars and stopwords dropped, final "s" stripped from words of >= strip_s_min_chars
     letters, order ignored). Among accepted candidates the highest similarity wins.
     MinHash over the set of character shingles (shingle_chars) of the normalized
     name, minhash_permutations hash functions h_i(x) = (a_i x + b_i) mod (2^61 - 1) with
     (a_i, b_i) from random.Random(MINHASH_SEED); x = first 8 bytes of blake2b(shingle).
     Names shorter than shingle_chars use the whole name as their only shingle.
     LSH: LSH_BANDS bands x (permutations / LSH_BANDS) rows; any shared band makes a
     candidate. Similarity = share of equal signature positions (MinHash estimate of the
     Jaccard similarity). The best candidate with similarity >= similarity_min wins
     (ties: more en articles, then alphabetical).
     With 32 bands of 4 rows the chance that a pair of true Jaccard 0.8 is never a
     candidate is (1 - 0.8^4)^32 ~ 5e-8.

CLI (3 days of the live streams):
  python -m trendpulse.gkg_match --start 2026-11-27 --end 2026-11-29
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
import unicodedata
from collections import Counter
from typing import Mapping

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES_PATH = os.path.join(REPO_ROOT, "rules", "live_rules_v1.yaml")
MINHASH_SEED = 20261130
LSH_BANDS = 32
_P = (1 << 61) - 1


# --------------------------------------------------------------------------- rules
def read_rule_block(path: str, block: str) -> dict:
    """Scalars of one top-level block of the rules file. "key: value" lines indented 2 spaces
    give "key"; lines indented 4 spaces under a "parent:" line with no value give "parent.key".
    List items and comments are skipped. Minimal reader for this file only (no YAML package
    in the standard library)."""
    out, inside, parent = {}, False, None
    with open(path, encoding="utf-8") as f:
        for line in f:
            if re.match(r"^\S", line):
                inside = line.split(":", 1)[0].strip() == block
                parent = None
                continue
            m = re.match(r"^( {2}| {4})(\w+):\s*(.*?)\s*$", line) if inside else None
            if not m:
                continue
            indent, name, val = len(m.group(1)), m.group(2), m.group(3)
            if indent == 2:
                if val == "" or val.startswith("#"):
                    parent = name
                    continue
                parent = None
            elif parent is None:
                continue
            else:
                name = f"{parent}.{name}"
            if val.startswith('"'):
                val = val[1:val.index('"', 1)]
            else:
                val = val.split("#", 1)[0].strip()
                for cast in (int, float):
                    try:
                        val = cast(val)
                        break
                    except ValueError:
                        pass
            out[name] = val
    if not out:
        raise ValueError(f"block {block!r} not found in {path}")
    return out


REQUIRED = ("shingle_chars", "minhash_permutations", "similarity_min", "place_rule", "person_org_rule",
            "word_min_chars", "stopwords", "strip_s_min_chars")


def load_rules(path: str = RULES_PATH) -> dict:
    r = read_rule_block(path, "name_matching")
    for k in REQUIRED:
        if k not in r:
            raise ValueError(f"name_matching.{k} missing in {path}")
    if r["minhash_permutations"] % LSH_BANDS:
        raise ValueError(f"minhash_permutations must be a multiple of {LSH_BANDS}")
    if r["place_rule"] != "exact" or r["person_org_rule"] != "minhash_candidates_word_set_equal":
        raise ValueError("unsupported place_rule / person_org_rule")
    return r


# --------------------------------------------------------------------------- names
def normalize(name: str) -> str:
    s = unicodedata.normalize("NFKD", name)
    return "".join(c for c in s if not unicodedata.combining(c) and c.isalnum()).lower()


def word_set(name: str, min_chars: int = 2, stopwords=("the", "of", "on", "and", "for"),
             strip_s_min: int = 4) -> frozenset[str]:
    """Words of the name: drop words shorter than min_chars and stopwords, strip a final "s"
    from words of >= strip_s_min letters. Order ignored."""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    stop = set(stopwords)
    out = set()
    for w in re.split(r"[^\w]+|_", s):
        if len(w) < min_chars or w in stop:
            continue
        if len(w) >= strip_s_min and w.endswith("s"):
            w = w[:-1]
        out.add(w)
    return frozenset(out)


def split_key(key: str) -> tuple[str, str]:
    kind, _, name = key.partition(":")
    return kind, name


def shingles(norm: str, k: int) -> set[str]:
    if not norm:
        return set()
    if len(norm) <= k:
        return {norm}
    return {norm[i:i + k] for i in range(len(norm) - k + 1)}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a or b else 0.0


class MinHasher:
    def __init__(self, num_perm: int, seed: int = MINHASH_SEED) -> None:
        rng = random.Random(seed)
        self.num_perm = num_perm
        self.ab = [(rng.randrange(1, _P), rng.randrange(0, _P)) for _ in range(num_perm)]
        self._cache: dict[str, tuple[int, ...]] = {}

    def _hashes(self, sh: str) -> tuple[int, ...]:
        got = self._cache.get(sh)
        if got is None:
            x = int.from_bytes(hashlib.blake2b(sh.encode("utf-8"), digest_size=8).digest(), "big") % _P
            got = self._cache[sh] = tuple((a * x + b) % _P for a, b in self.ab)
        return got

    def signature(self, sh: set[str]) -> tuple[int, ...] | None:
        if not sh:
            return None
        return tuple(map(min, zip(*(self._hashes(s) for s in sh))))


def estimate(sig_a, sig_b) -> float:
    return sum(x == y for x, y in zip(sig_a, sig_b)) / len(sig_a)


# --------------------------------------------------------------------------- matching
def match_keys(ko_keys: Mapping[str, int], en_keys: Mapping[str, int], rules: dict | None = None) -> dict:
    """{ko_key: {"en": en_key or None, "method": "exact"|"minhash"|"none", "similarity": float|None}}.
    ``*_keys`` map key -> article count (used only to break ties)."""
    rules = rules or load_rules()
    k, n_perm, thr = rules["shingle_chars"], rules["minhash_permutations"], rules["similarity_min"]
    rows = n_perm // LSH_BANDS
    exact_only = {"L"}                                  # place_rule: exact
    stops = tuple(w.strip() for w in rules["stopwords"].split(",") if w.strip())
    _ws_cache: dict[str, frozenset] = {}

    def words(key: str) -> frozenset:
        got = _ws_cache.get(key)
        if got is None:
            got = _ws_cache[key] = word_set(split_key(key)[1], rules["word_min_chars"], stops,
                                            rules["strip_s_min_chars"])
        return got

    def better(cand, cur):          # (sim, en_key) vs current best
        if cur is None:
            return True
        if cand[0] != cur[0]:
            return cand[0] > cur[0]
        ca, cb = en_keys.get(cand[1], 0), en_keys.get(cur[1], 0)
        return ca > cb if ca != cb else cand[1] < cur[1]

    exact_index: dict[tuple[str, str], str] = {}
    for key in en_keys:
        kind, name = split_key(key)
        nk = (kind, normalize(name))
        if not nk[1]:
            continue
        cur = exact_index.get(nk)
        if cur is None or better((1.0, key), (1.0, cur)):
            exact_index[nk] = key

    result: dict[str, dict] = {}
    rest: dict[str, tuple] = {}
    for key in ko_keys:
        kind, name = split_key(key)
        norm = normalize(name)
        hit = exact_index.get((kind, norm)) if norm else None
        if hit is not None:
            result[key] = {"en": hit, "method": "exact", "similarity": 1.0}
        else:
            result[key] = {"en": None, "method": "none", "similarity": None}
            if norm and kind not in exact_only and words(key):
                rest[key] = (kind, norm)

    mh = MinHasher(n_perm)
    bands: dict[tuple, list[str]] = {}
    sigs: dict[str, tuple] = {}
    for key, (kind, norm) in rest.items():
        sig = sigs[key] = mh.signature(shingles(norm, k))
        for b in range(LSH_BANDS):
            bands.setdefault((kind, b, sig[b * rows:(b + 1) * rows]), []).append(key)
    best: dict[str, tuple[float, str]] = {}
    if bands:
        kinds = {kind for kind, _ in rest.values()}
        for en_key in en_keys:
            kind, name = split_key(en_key)
            if kind not in kinds:
                continue
            sig = mh.signature(shingles(normalize(name), k))
            if sig is None:
                continue
            cands = set()
            for b in range(LSH_BANDS):
                cands.update(bands.get((kind, b, sig[b * rows:(b + 1) * rows]), ()))
            for ko in cands:
                s = estimate(sigs[ko], sig)
                if s >= thr and better((s, en_key), best.get(ko)) and words(ko) == words(en_key):
                    best[ko] = (s, en_key)
    for ko, (s, en_key) in best.items():
        result[ko] = {"en": en_key, "method": "minhash", "similarity": s}
    return result


# --------------------------------------------------------------------------- CLI
def key_counts(root: str, start: str, end: str) -> tuple[Counter, dict]:
    from trendpulse.gkg import StreamStats, iter_articles
    st = StreamStats(raw_sha256=hashlib.sha256())
    c: Counter = Counter()
    for a in iter_articles(start, end, root=root, stats=st):
        c.update(a.keys)
    return c, {"articles": st.articles, "files": st.files_read, "input_sha256": st.raw_sha256.hexdigest()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--live", default=os.path.join(REPO_ROOT, "data", "gdelt_live"))
    ap.add_argument("--rules", default=RULES_PATH)
    ap.add_argument("--examples", type=int, default=20)
    ap.add_argument("--results", default=os.path.join(REPO_ROOT, "experiments", "results", "gkg", "live"))
    args = ap.parse_args()

    rules = load_rules(args.rules)
    t0 = time.time()
    ko, ko_in = key_counts(os.path.join(args.live, "ko"), args.start, args.end)
    en, en_in = key_counts(os.path.join(args.live, "en"), args.start, args.end)
    t1 = time.time()
    res = match_keys(ko, en, rules)
    t2 = time.time()

    by_kind = {}
    for key, r in res.items():
        kind = split_key(key)[0]
        d = by_kind.setdefault(kind, {"ko_keys": 0, "exact": 0, "minhash": 0, "none": 0})
        d["ko_keys"] += 1
        d[r["method"]] += 1
    total = {m: sum(d[m] for d in by_kind.values()) for m in ("ko_keys", "exact", "minhash", "none")}
    mh = sorted(((k, r) for k, r in res.items() if r["method"] == "minhash"),
                key=lambda kr: (-ko[kr[0]], kr[0]))
    rng = random.Random(MINHASH_SEED)
    sample = sorted(rng.sample(mh, min(args.examples, len(mh))), key=lambda kr: (-ko[kr[0]], kr[0]))
    k = rules["shingle_chars"]

    def ex(kr):
        key, r = kr
        true_j = jaccard(shingles(normalize(split_key(key)[1]), k), shingles(normalize(split_key(r["en"])[1]), k))
        return {"ko": key, "en": r["en"], "minhash_similarity": r["similarity"], "true_jaccard": round(true_j, 3),
                "ko_articles": ko[key], "en_articles": en[r["en"]]}

    with open(args.rules, "rb") as f:
        rules_sha = hashlib.sha256(f.read()).hexdigest()
    report = {
        "command": " ".join([os.path.basename(sys.executable), "-m", "trendpulse.gkg_match"] + sys.argv[1:]),
        "run_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "range": [args.start, args.end],
        "rules": {"path": "rules/live_rules_v1.yaml", "sha256": rules_sha, "name_matching": rules},
        "minhash_seed": MINHASH_SEED, "lsh": {"bands": LSH_BANDS, "rows": rules["minhash_permutations"] // LSH_BANDS},
        "example_sample_seed": MINHASH_SEED,
        "input": {"ko": ko_in, "en": en_in, "en_keys": len(en)},
        "counts": total, "by_kind": by_kind,
        "minhash_examples": [ex(kr) for kr in sample],
        "minhash_top_by_ko_articles": [ex(kr) for kr in mh[:args.examples]],
        "seconds": {"read_streams": round(t1 - t0, 1), "match": round(t2 - t1, 1)},
    }
    os.makedirs(args.results, exist_ok=True)
    out = os.path.join(args.results, f"name_match_{args.start}_{args.end}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"ko keys {total['ko_keys']:,}  exact {total['exact']:,}  minhash {total['minhash']:,}  "
          f"unmatched {total['none']:,}   (en keys {len(en):,})")
    for kind, d in sorted(by_kind.items()):
        print(f"  {kind}: {d}")
    print(f"\n{len(sample)} MinHash matches (random sample, seed {MINHASH_SEED}):")
    for e in report["minhash_examples"]:
        print(f"  {e['minhash_similarity']:.3f} (J {e['true_jaccard']:.3f})  {e['ko']}  ->  {e['en']}")
    print(f"\nread {report['seconds']['read_streams']} s, match {report['seconds']['match']} s; saved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
