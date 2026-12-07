"""Post-hoc v2 Korean coverage: place + theme + time instead of names (rules/live_rules_posthoc_v2.yaml).

Event signature (from the event's articles, rules v1 event.articles = [surge, surge + 24h]):
  places  the 3 places mentioned by the most articles (an article counts a place once);
          city = GKG type 3/4 with coordinates, state = type 2/5 (normalized name + country code),
          country = type 1 (country code); ties: more articles, then identity text
  themes  the 5 themes with the highest tf * idf; tf = share of event articles carrying the theme,
          idf = ln(N / df) over the 30-day en corpus (df = 0 counts as 1); ties: score, then name
A ko article matches when (a) one of its places matches a signature place (city: a type 3/4 place
within 50 km; state: type 2/5 with the same name and country; country: any place with the same
country code) AND (b) it carries >= 2 signature themes (>= 3 when every signature place is a country).
The event's Korean articles = matched articles UNION the articles of its v1 name-matched ko keys (one
per URL); rules v1 korean_coverage (gkg_gap.coverage) is applied to them unchanged.

Articles are tuples (ts, url, themes, places, ...) as gkg_truth.index_slim_articles gives them;
ko articles additionally carry their keys: (ts, url, themes, places, keys).
"""
from __future__ import annotations

import bisect
import gzip
import json
import math
import os
import re
from collections import Counter

from trendpulse.gkg import FILE_RE, GkgConfig, list_days, make_keys, ts_to_epoch
from trendpulse.gkg_truth import haversine_km

RULES_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rules",
                          "live_rules_posthoc_v2.yaml")
H, D = 3600, 86400
CITY, STATE, COUNTRY = "city", "state", "country"


def load_rules(path: str = RULES_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        text = f.read()

    def num(name, cast=int):
        m = re.search(rf"^\s*{name}:\s*([0-9.]+)", text, re.M)
        if not m:
            raise ValueError(f"{path}: {name} not found")
        return cast(m.group(1))
    if not re.search(r"^status:\s*post_hoc", text, re.M):
        raise ValueError(f"{path}: status post_hoc expected")
    counts = [int(x) for x in re.findall(r"^\s{4}count:\s*(\d+)", text, re.M)]
    if len(counts) != 2:
        raise ValueError(f"{path}: signature place / theme counts not found")
    corpus = re.search(r"^\s*idf_corpus:.*?(\d{4}-\d{2}-\d{2})\s*\.\.\s*(\d{4}-\d{2}-\d{2})", text, re.M)
    if not corpus:
        raise ValueError(f"{path}: idf_corpus range not found")
    return {"n_places": counts[0], "n_themes": counts[1], "city_km": num("place_city_km", float),
            "idf_range": (corpus.group(1), corpus.group(2)),
            "themes_min": num("themes_min"), "themes_min_country_only": num("themes_min_country_only")}


def _norm(name: str) -> str:
    return " ".join(str(name).lower().split())


def place_identity(p) -> tuple | None:
    """(kind, identity text, lat, lon) of a slim place [name, type, country, lat, lon], or None."""
    try:
        name, typ, cc = p[0], int(p[1]), (p[2] or "").strip()
    except (IndexError, TypeError, ValueError):
        return None
    lat = p[3] if len(p) > 3 else None
    lon = p[4] if len(p) > 4 else None
    if typ in (3, 4):
        if lat is None or lon is None:
            return None
        return (CITY, f"{typ}|{_norm(name)}|{cc}", float(lat), float(lon))
    if typ in (2, 5):
        return (STATE, f"{_norm(name)}|{cc}", None, None)
    if typ == 1 and cc:
        return (COUNTRY, cc, None, None)
    return None


def signature(articles, df: Counter, n_docs: int, rules: dict) -> dict:
    """Signature places and themes of an event from its articles."""
    pc, first = Counter(), {}
    tc = Counter()
    for a in articles:
        ids = {}
        for p in a[3] or ():
            pid = place_identity(p)
            if pid is not None:
                ids.setdefault((pid[0], pid[1]), pid)
        for k, pid in ids.items():
            pc[k] += 1
            first.setdefault(k, pid)
        tc.update(set(a[2] or ()))
    n = len(articles)
    places = [{"kind": k[0], "id": k[1], "lat": first[k][2], "lon": first[k][3], "articles": c}
              for k, c in sorted(pc.items(), key=lambda kv: (-kv[1], f"{kv[0][0]}|{kv[0][1]}"))[:rules["n_places"]]]
    scored = [(t, (c / n) * math.log(n_docs / max(df.get(t, 0), 1))) for t, c in tc.items()] if n else []
    themes = [{"theme": t, "score": s} for t, s in sorted(scored, key=lambda x: (-x[1], x[0]))[:rules["n_themes"]]]
    country_only = bool(places) and all(p["kind"] == COUNTRY for p in places)
    return {"places": places, "themes": themes, "country_only": country_only, "articles": n}


def place_match(sig_place: dict, ko_places, rules: dict) -> bool:
    for p in ko_places or ():
        pid = place_identity(p)
        if sig_place["kind"] == CITY:
            if pid is not None and pid[0] == CITY and \
                    haversine_km(sig_place["lat"], sig_place["lon"], pid[2], pid[3]) <= rules["city_km"]:
                return True
        elif sig_place["kind"] == STATE:
            if pid is not None and pid[0] == STATE and pid[1] == sig_place["id"]:
                return True
        else:                                   # country: any place with the same country code
            try:
                if (p[2] or "").strip() == sig_place["id"]:
                    return True
            except (IndexError, TypeError):
                continue
    return False


def article_matches(sig: dict, ko_themes, ko_places, rules: dict) -> bool:
    if not sig["places"]:
        return False
    need = rules["themes_min_country_only"] if sig["country_only"] else rules["themes_min"]
    themes = set(ko_themes or ())
    if sum(1 for t in sig["themes"] if t["theme"] in themes) < need:
        return False
    return any(place_match(p, ko_places, rules) for p in sig["places"])


def korean_times(sig: dict, surge: float, ko_articles, v1_ko_keys, rules: dict,
                 ko_ts: list | None = None) -> tuple[list[float], dict]:
    """Times of the event's Korean articles in [surge - 8d, surge + 7d): v2 matches UNION the articles of
    its v1 ko keys, one per URL (an article without URL counts once per (ts, first key)).
    ``ko_articles`` in time order; ``ko_ts`` = their times (to cut the window with bisect)."""
    lo, hi = surge - 8 * D, surge + 7 * D
    if ko_ts is not None:
        ko_articles = ko_articles[bisect.bisect_left(ko_ts, lo):bisect.bisect_left(ko_ts, hi)]
    v1 = set(v1_ko_keys or ())
    seen, times, n_v2, n_v1, w_v2, w_v1 = set(), [], 0, 0, 0, 0
    for a in ko_articles:
        if not (lo <= a[0] < hi):
            continue
        by_v1 = bool(v1 and v1.intersection(a[4]))
        by_v2 = article_matches(sig, a[2], a[3], rules)
        if not (by_v1 or by_v2):
            continue
        ident = a[1] or (a[0], a[4][0] if a[4] else "")
        if ident in seen:
            continue
        seen.add(ident)
        times.append(a[0])
        n_v1 += by_v1
        n_v2 += by_v2
        if a[0] >= surge - D:                               # inside the coverage window [S - 24h, S + 7d)
            w_v1 += by_v1
            w_v2 += by_v2
    return times, {"matched": len(times), "by_v2_rule": n_v2, "by_v1_names": n_v1,
                   "window_by_v2_rule": w_v2, "window_by_v1_names": w_v1}


# --------------------------------------------------------------------------- reading slim files
def theme_df(root: str, start: str, end: str) -> tuple[int, Counter]:
    """(articles, {theme: articles carrying it}) over the en slim files of [start, end] (URLs not de-duplicated,
    like gkg_truth.index_slim_articles)."""
    df, n = Counter(), 0
    for day in list_days(root, start, end):
        d = os.path.join(root, "slim", day)
        for name in sorted(x for x in os.listdir(d) if FILE_RE.match(x)):
            with gzip.open(os.path.join(d, name), "rt", encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        df.update(set(json.loads(line).get("themes") or ()))
                        n += 1
    return n, df


def read_ko_articles(root: str, start: str, end: str) -> list[tuple]:
    """Every ko slim article of [start, end]: (ts, url, themes, places, keys), in time order."""
    cfg, out = GkgConfig(), []
    for day in list_days(root, start, end):
        d = os.path.join(root, "slim", day)
        for name in sorted(x for x in os.listdir(d) if FILE_RE.match(x)):
            with gzip.open(os.path.join(d, name), "rt", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    out.append((ts_to_epoch(rec["ts"]), (rec.get("url") or "").strip(), tuple(rec.get("themes") or ()),
                                rec.get("places") or [], tuple(make_keys(rec, cfg)[0])))
    out.sort(key=lambda a: a[0])
    return out


# --------------------------------------------------------------------------- live use (cards)
def load_or_build_df(en_root: str, start: str, end: str, cache_path: str) -> tuple[int, Counter]:
    """Theme document frequencies of the fixed idf corpus, computed once and kept in ``cache_path``
    (the corpus range is fixed by the rules, so the numbers never change)."""
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            c = json.load(f)
        if c.get("range") == [start, end]:
            return c["articles"], Counter(c["df"])
    n, df = theme_df(en_root, start, end)
    if n == 0:
        raise ValueError(f"idf corpus {start} .. {end} has no en articles under {en_root}")
    os.makedirs(os.path.dirname(os.path.abspath(cache_path)), exist_ok=True)
    tmp = cache_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"range": [start, end], "articles": n, "df": dict(df)}, f)
    os.replace(tmp, cache_path)
    return n, df


def event_coverage(rows, surge: dict, en_idx: dict, ko_articles, ko_slots, df: Counter, n_docs: int,
                   rules: dict, gap_rules: dict) -> dict:
    """{event_id: v2 result} for gkg_gap.compute_gaps rows (v1 ko_keys are taken from each row)."""
    from trendpulse import gkg_gap
    ko_ts = [a[0] for a in ko_articles]
    out = {}
    for r in rows:
        arts = gkg_gap.event_articles(r["keys"], surge, en_idx, gap_rules["url_window_hours"])
        s = r["surge_time"]
        sig = signature(arts, df, n_docs, rules)
        times, info = korean_times(sig, s, ko_articles, r.get("ko_keys"), rules, ko_ts)
        cov = gkg_gap.coverage(s, times, ko_slots, gap_rules)
        gap = cov["gap_seconds"]
        out[r["event_id"]] = {"class": cov["class"], "gap_hours": None if gap is None else gap / H,
                              "first_covered_time": cov["first_covered_time"], "baseline_b": cov["baseline_b"],
                              "threshold": cov["threshold"], "bin_counts": cov["bin_counts"], "match": info,
                              "signature": {"places": [f"{p['kind']}:{p['id']}" for p in sig["places"]],
                                            "themes": [t["theme"] for t in sig["themes"]],
                                            "country_only": sig["country_only"]}}
    return out
