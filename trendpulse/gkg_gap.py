"""Event grouping, Korean coverage gap and 4 classes (rules/live_rules_v1.yaml, step 7).

Inputs (all plain data, so the logic is testable without the streams):
  new_events     GkgEngine.new_events of the overseas (en) engine: [{"t", "key", "kind"}, ...]
  en_articles    {en key: [(ts, url), ...]}  articles of each new-issue key (en stream)
  ko_articles    {ko key: [(ts, url), ...]}  articles of each matched ko key (ko stream)
  matches        gkg_match.match_keys result {ko key: {"en": en key or None, ...}}
  ko_data_slots  epoch seconds of every ko slot that has a slim file (not .missing)

Rules (numbers read from the rules file; every formula text is checked word for word, so a
changed rule stops the run instead of being silently ignored):
  surge_time(key)  first "first" entry event of the key in new_events
  grouping         keys a, b are linked if |S_a - S_b| <= time_window_hours and
                   Jaccard(URLs of a in [S_a, S_a + url_window_hours], same for b) >= jaccard_min;
                   linked keys are merged with union-find.
  coverage         day bins [S - 24h + i*24h, S + i*24h), i = 0..7; baseline b = mean Korean
                   articles per day over the 7 day bins of [S - 8d, S - 1d) that have ko data
                   (b = 0 if none); a bin is covered if count >= 1 (b < if_b_below) or
                   count >= max(2, 2b); gap = first Korean article in the first covered bin - S.
  classes          korea_first (gap < 0), 0-6h (0 <= gap <= 6h), 6h-7d (6h < gap <= 7d),
                   none_within_7d (no covered bin).

  event (v1.2)     surge_time = earliest surge_time of its keys; Korean articles = union of the
                   articles of every ko key matched to any of its en keys, one per URL (an article
                   without URL counts once per (ts, ko key)); no matched ko key -> none_within_7d,
                   ko_keys = [], counted as name_unmatched by summarize(); event articles (for the
                   disaster and location rules) = event_articles().
"""
from __future__ import annotations

import bisect
import os
from collections import defaultdict
from datetime import datetime, timezone

from trendpulse.gkg_match import RULES_PATH, read_rule_block

H = 3600
D = 86400
CLASSES = ("korea_first", "0-6h", "6h-7d", "none_within_7d")

_EXPECTED_TEXT = {
    "korean_coverage": {
        "window": '{from: "surge_time - 24h", to: "surge_time + 7d"}',
        "day": "24-hour bins starting at surge_time - 24h (8 bins in the window)",
        "baseline_b.interval": "[surge_time - 8d, surge_time - 1d)",
        "baseline_b.no_data_days": "b = 0",
        "covered_day.then": "articles that day >= 1",
        "covered_day.else": "articles that day >= max(2, 2 * b)",
    },
    "gap_classes": {"gap": "time of the first Korean article in the first covered day bin - surge_time"},
    "event_grouping": {"merge": "union-find"},
    "event": {
        "surge_time": "earliest surge_time of the event's keys",
        "korean_articles": "union of the articles of every ko key matched to any of the event's en keys, one per URL",
        "no_matched_ko_key": "class none_within_7d; counted separately as name_unmatched in the L2 report",
        "articles": "union over the event's en keys of each key's articles in "
                    "[surge_time(key), surge_time(key) + url_window_hours], one per URL",
    },
}
_EXPECTED_LINES = [
    '    - {name: korea_first, rule: "gap < 0"}',
    '    - {name: "0-6h", rule: "0 <= gap <= 6h"}',
    '    - {name: "6h-7d", rule: "6h < gap <= 7d"}',
    '    - {name: none_within_7d, rule: "no covered day within the window"}',
]


def load_rules(path: str = RULES_PATH) -> dict:
    cov = read_rule_block(path, "korean_coverage")
    grp = read_rule_block(path, "event_grouping")
    gap = read_rule_block(path, "gap_classes")
    got = {"korean_coverage": cov, "gap_classes": gap, "event_grouping": grp,
           "event": read_rule_block(path, "event")}
    for block, exp in _EXPECTED_TEXT.items():
        for k, v in exp.items():
            if got[block].get(k) != v:
                raise ValueError(f"rules {block}.{k} = {got[block].get(k)!r}, code implements {v!r}")
    with open(path, encoding="utf-8") as f:
        lines = [line.rstrip("\r\n").split("  #")[0].rstrip() for line in f]
    for line in _EXPECTED_LINES:
        if line not in lines:
            raise ValueError(f"rules gap_classes line missing or changed: {line}")
    return {"time_window_hours": float(grp["time_window_hours"]), "jaccard_min": float(grp["jaccard_min"]),
            "url_window_hours": float(grp["url_window_hours"]),
            "if_b_below": float(cov["covered_day.if_b_below"]), "path": os.path.relpath(path)}


# --------------------------------------------------------------------------- surge / grouping
def surge_times(new_events) -> dict[str, float]:
    out: dict[str, float] = {}
    for ev in new_events:
        if ev.get("kind") == "first":
            k, t = ev["key"], float(ev["t"])
            if k not in out or t < out[k]:
                out[k] = t
    return out


def _urls_after(arts, start: float, hours: float) -> set[str]:
    end = start + hours * H
    return {u for ts, u in arts if start <= ts <= end and u}


def group_events(surge: dict[str, float], en_articles: dict, rules: dict) -> list[list[str]]:
    keys = sorted(surge, key=lambda k: (surge[k], k))
    urls = {k: _urls_after(en_articles.get(k, ()), surge[k], rules["url_window_hours"]) for k in keys}
    parent = {k: k for k in keys}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    win = rules["time_window_hours"] * H
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            if surge[b] - surge[a] > win:
                break                                   # keys are sorted by surge time
            ua, ub = urls[a], urls[b]
            if ua and ub and len(ua & ub) / len(ua | ub) >= rules["jaccard_min"]:
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
    groups = defaultdict(list)
    for k in keys:
        groups[find(k)].append(k)
    return sorted(groups.values(), key=lambda g: (min(surge[k] for k in g), min(g)))


# --------------------------------------------------------------------------- coverage
def classify(gap: float | None) -> str:
    if gap is None:
        return "none_within_7d"
    if gap < 0:
        return "korea_first"
    if gap <= 6 * H:
        return "0-6h"
    if gap <= 7 * D:
        return "6h-7d"
    return "none_within_7d"


def coverage(surge: float, ko_times: list[float], ko_data_slots: list[int], rules: dict) -> dict:
    """ko_times: Korean article times of the event (any order); ko_data_slots: sorted slot times."""
    times = sorted(ko_times)

    def count(a, b):
        return bisect.bisect_left(times, b) - bisect.bisect_left(times, a)

    def has_data(a, b):
        i = bisect.bisect_left(ko_data_slots, a)
        return i < len(ko_data_slots) and ko_data_slots[i] < b

    base = []
    for j in range(7):                                   # [S - 8d, S - 1d) in 7 day bins
        a = surge - 8 * D + j * D
        if has_data(a, a + D):
            base.append(count(a, a + D))
    b = sum(base) / len(base) if base else 0.0
    need = 1 if b < rules["if_b_below"] else max(2.0, 2.0 * b)
    bins, first = [], None
    for i in range(8):                                   # [S - 24h, S + 7d) in 8 day bins
        a = surge - D + i * D
        n = count(a, a + D)
        bins.append(n)
        if first is None and n >= need:
            first = times[bisect.bisect_left(times, a)]
    gap = None if first is None else first - surge
    return {"baseline_b": b, "baseline_data_days": len(base), "threshold": need, "bin_counts": bins,
            "first_covered_time": first, "gap_seconds": gap, "class": classify(gap)}


# --------------------------------------------------------------------------- rows
def iso(t: float | None) -> str | None:
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def compute_gaps(new_events, en_articles: dict, ko_articles: dict, matches: dict,
                 ko_data_slots, rules: dict | None = None) -> list[dict]:
    rules = rules or load_rules()
    surge = surge_times(new_events)
    events = group_events(surge, en_articles, rules)
    ko_for_en = defaultdict(list)
    for ko_key, m in matches.items():
        en_key = m.get("en") if isinstance(m, dict) else m
        if en_key:
            ko_for_en[en_key].append(ko_key)
    slots = sorted(ko_data_slots)
    rows = []
    for n, keys in enumerate(events, 1):
        s = min(surge[k] for k in keys)
        ko_keys = sorted({kk for k in keys for kk in ko_for_en.get(k, ())})
        seen, times = set(), []
        for kk in ko_keys:
            for ts, url in ko_articles.get(kk, ()):
                ident = url or (ts, kk)
                if ident not in seen:
                    seen.add(ident)
                    times.append(ts)
        cov = coverage(s, times, slots, rules)
        gap = cov["gap_seconds"]
        rows.append({"event_id": f"E{n:04d}", "keys": keys, "surge_time": s, "surge_time_utc": iso(s),
                     "ko_keys": ko_keys, "first_covered_time": cov["first_covered_time"],
                     "first_covered_utc": iso(cov["first_covered_time"]),
                     "gap_hours": None if gap is None else gap / H, "class": cov["class"],
                     "baseline_b": cov["baseline_b"], "baseline_data_days": cov["baseline_data_days"],
                     "threshold": cov["threshold"], "bin_counts": cov["bin_counts"]})
    return rows


def event_articles(keys, surge: dict[str, float], articles: dict, hours: float) -> list:
    """Rules v1.2 event.articles: union over the keys of each key's articles in
    [surge(key), surge(key) + hours], one per URL. ``articles``: {key: [(ts, url, ...), ...]};
    the tuples are returned as given (extra fields such as themes and places are kept)."""
    seen, out = set(), []
    for k in sorted(keys, key=lambda k: (surge[k], k)):
        s = surge[k]
        for a in sorted(articles.get(k, ()), key=lambda a: (a[0], a[1])):
            if not (s <= a[0] <= s + hours * H):
                continue
            ident = a[1] or (a[0], k)
            if ident not in seen:
                seen.add(ident)
                out.append(a)
    return out


def summarize(rows: list[dict]) -> dict:
    """Counts per class, plus name_unmatched (events without any matched ko key, rules v1.2)."""
    out = {c: 0 for c in CLASSES}
    for r in rows:
        out[r["class"]] += 1
    out["events"] = len(rows)
    out["name_unmatched"] = sum(1 for r in rows if not r["ko_keys"])
    return out


def index_articles(articles, keys) -> dict[str, list[tuple[int, str]]]:
    """{key: [(ts, url), ...]} for the given keys from an iterable of GkgArticle (one pass)."""
    want = set(keys)
    out: dict[str, list] = {k: [] for k in want}
    for a in articles:
        for k in a.keys:
            if k in want:
                out[k].append((a.ts, a.url))
    return out
