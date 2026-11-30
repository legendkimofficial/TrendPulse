"""Name matching: ko engine keys -> en engine keys (rules/live_rules_v1.yaml, name_matching).

Rules v1.2 (name_matching):

  1. Same kind only: a key is "P:<name>", "O:<name>" or "L:<name>"; P matches only P, etc.
  2. normalize(name): NFKD, accents dropped, lower-case, only letters and digits kept
     ("Lee Jae-myung" -> "leejaemyung").
  3. Exact: a ko key whose normalized name equals an en key's normalized name of the same kind.
  4. Places (L): nothing more (place_rule "exact").
     Persons / organizations (P, O): otherwise an en key of the same kind with an equal
     word_set (person_org_rule "word_set_equal"): words split on non-letters/digits, words
     shorter than word_min_chars and stopwords dropped, order ignored.
  Ties (several en keys): most en articles, then alphabetical.
  MinHash (MinHasher, shingles) is no longer used for acceptance since v1.2 (equal word sets
  already decided every MinHash match); the helpers stay for reports and tests.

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


REQUIRED = ("place_rule", "person_org_rule", "word_min_chars", "stopwords")


def load_rules(path: str = RULES_PATH) -> dict:
    r = read_rule_block(path, "name_matching")
    for k in REQUIRED:
        if k not in r:
            raise ValueError(f"name_matching.{k} missing in {path}")
    if "strip_s_min_chars" in r:
        raise ValueError("strip_s_min_chars was removed in rules v1.2")
    if r["place_rule"] != "exact" or r["person_org_rule"] != "word_set_equal":
        raise ValueError("unsupported place_rule / person_org_rule")
    return r


# --------------------------------------------------------------------------- names
def normalize(name: str) -> str:
    s = unicodedata.normalize("NFKD", name)
    return "".join(c for c in s if not unicodedata.combining(c) and c.isalnum()).lower()


def word_set(name: str, min_chars: int = 2, stopwords=("the", "of", "on", "and", "for")) -> frozenset[str]:
    """Words of the name: drop words shorter than min_chars and stopwords. Order ignored."""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    stop = set(stopwords)
    out = set()
    for w in re.split(r"[^\w]+|_", s):
        if len(w) < min_chars or w in stop:
            continue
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
    """{ko_key: {"en": en_key or None, "method": "exact"|"word_set"|"none"}}.
    ``*_keys`` map key -> article count (used only to break ties)."""
    rules = rules or load_rules()
    stops = tuple(w.strip() for w in rules["stopwords"].split(",") if w.strip())
    min_chars = rules["word_min_chars"]
    exact_only = {"L"}                                  # place_rule: exact

    def pick(index, ident, key):                        # most en articles, then alphabetical
        cur = index.get(ident)
        if cur is None or (en_keys.get(key, 0), cur) > (en_keys.get(cur, 0), key):
            index[ident] = key

    exact_index: dict[tuple, str] = {}
    word_index: dict[tuple, str] = {}
    for key in en_keys:
        kind, name = split_key(key)
        norm = normalize(name)
        if norm:
            pick(exact_index, (kind, norm), key)
        if kind not in exact_only:
            ws = word_set(name, min_chars, stops)
            if ws:
                pick(word_index, (kind, ws), key)

    result: dict[str, dict] = {}
    for key in ko_keys:
        kind, name = split_key(key)
        norm = normalize(name)
        hit = exact_index.get((kind, norm)) if norm else None
        if hit is not None:
            result[key] = {"en": hit, "method": "exact"}
            continue
        if kind not in exact_only:
            ws = word_set(name, min_chars, stops)
            hit = word_index.get((kind, ws)) if ws else None
            if hit is not None:
                result[key] = {"en": hit, "method": "word_set"}
                continue
        result[key] = {"en": None, "method": "none"}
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
        d = by_kind.setdefault(kind, {"ko_keys": 0, "exact": 0, "word_set": 0, "none": 0})
        d["ko_keys"] += 1
        d[r["method"]] += 1
    total = {m: sum(d[m] for d in by_kind.values()) for m in ("ko_keys", "exact", "word_set", "none")}
    ws = sorted(((k, r) for k, r in res.items() if r["method"] == "word_set"), key=lambda kr: (-ko[kr[0]], kr[0]))
    rng = random.Random(MINHASH_SEED)
    sample = sorted(rng.sample(ws, min(args.examples, len(ws))), key=lambda kr: (-ko[kr[0]], kr[0]))

    def ex(kr):
        key, r = kr
        return {"ko": key, "en": r["en"], "ko_articles": ko[key], "en_articles": en[r["en"]]}

    with open(args.rules, "rb") as f:
        rules_sha = hashlib.sha256(f.read()).hexdigest()
    report = {
        "command": " ".join([os.path.basename(sys.executable), "-m", "trendpulse.gkg_match"] + sys.argv[1:]),
        "run_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "range": [args.start, args.end],
        "rules": {"path": "rules/live_rules_v1.yaml", "sha256": rules_sha, "name_matching": rules},
        "example_sample_seed": MINHASH_SEED,
        "input": {"ko": ko_in, "en": en_in, "en_keys": len(en)},
        "counts": total, "by_kind": by_kind,
        "word_set_examples": [ex(kr) for kr in sample],
        "word_set_top_by_ko_articles": [ex(kr) for kr in ws[:args.examples]],
        "seconds": {"read_streams": round(t1 - t0, 1), "match": round(t2 - t1, 1)},
    }
    os.makedirs(args.results, exist_ok=True)
    out = os.path.join(args.results, f"name_match_{args.start}_{args.end}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"ko keys {total['ko_keys']:,}  exact {total['exact']:,}  word_set {total['word_set']:,}  "
          f"unmatched {total['none']:,}   (en keys {len(en):,})")
    for kind, d in sorted(by_kind.items()):
        print(f"  {kind}: {d}")
    print(f"\n{len(sample)} word-set matches (random sample, seed {MINHASH_SEED}):")
    for e in report["word_set_examples"]:
        print(f"  {e['ko']}  ->  {e['en']}")
    print(f"\nread {report['seconds']['read_streams']} s, match {report['seconds']['match']} s; saved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
