"""Live dashboard snapshot (step 10, supplement): the "신규 이슈" and "반짝·꾸준" tabs, key detail and
the question box of the live screen read only data/gdelt_live/snapshot.json, written atomically by
scripts/gkg_live_update.py next to cards.json.

build_snapshot(en_engine, en_root, now, prev) -> dict
  t          the en engine's latest judged snapshot time (hourly in stream time)
  tabs       same shape as one stored snapshot of the 2024 cache (gkg_cache._Collector.payload):
               major  168 h Top 20 per key kind (used by the question box)
               new    72 h new issues, qualified keys by lift, 20 per kind; ``in_top_k`` marks the
                      engine's new-issue Top K (new_k) of all kinds
               trend  168 h Top M candidates labelled by (r168+α)/(r720+α); per kind three groups
                      of 10: rising (ratio desc), cooling (ratio asc), steady (168 h score order)
             each tab: status, elapsed_days, warmup_days, days_left, label_ko ("준비 중 (N일 남음)"
             while warming up: new issues 7 days, rising/steady/cooling 21 days; rows stay empty)
  evidence   per displayed key: total articles in the last 168 h and the newest 20 (article idx)
  articles   {idx: {ts, domain, url, title, keys}}: evidence articles, idx numbered 1.. per snapshot
  hourly     articles per UTC hour over the last 168 h for every displayed key (slim files,
             URLs de-duplicated; same key rules as the engine: gkg.make_keys, default GkgConfig)
  history    bias-corrected rates r72 / r168 / r720 of watched keys, one point per engine
             snapshot, carried over from the previous snapshot.json and trimmed to 168 h; a key is
             watched while it was displayed in the last 168 h (first point = when first displayed)
  events     the en engine's new-issue entry events of the last 30 days

LiveReader wraps a snapshot dict with the CacheReader methods the 2024 routes and the question
box use (snapshot, find_row, evidence, series, rates_at, key_events, cooccurring, lookup_articles),
so the same /key, /series and /ask logic runs on the live state.
"""
from __future__ import annotations

import gzip
import json
import math
import os
import time
from collections import Counter, deque
from datetime import datetime, timezone

from trendpulse.gkg import FILE_RE, GkgConfig, list_days, make_keys, ts_to_epoch
from trendpulse.gkg_cache import KINDS, LABEL_KO_ALL, trend_groups
from trendpulse.gkg_engine import LABELS_KO, smoothed_ratio, trend_label

SNAPSHOT_VERSION = 1
H, D = 3600, 86400
TOP_N = 20
TREND_GROUP_N = 10
EVIDENCE_LIMIT = 20
HOURS = 168                 # hourly counts, evidence totals and rate history cover the last 7 days
EVENT_DAYS = 30


def iso(t) -> str | None:
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def readiness(status: str, elapsed_days: float | None, warmup_days: float) -> dict:
    """Tab status plus the text shown instead of rows: "준비 중 (N일 남음)" while warming up."""
    left = max(0.0, warmup_days - (elapsed_days or 0.0))
    if status == "warming_up":
        label = f"준비 중 ({math.ceil(left)}일 남음)" if left > 0 else "준비 중"
    elif status == "insufficient":
        label = "근거 부족 (빠진 15분 슬롯 5% 초과로 보류)"
    elif status == "waiting":
        label = "준비 중 (엔진 스냅샷 없음)"
    else:
        label = ""
    return {"status": status, "elapsed_days": None if elapsed_days is None else round(elapsed_days, 3),
            "warmup_days": warmup_days, "days_left": round(left, 3), "label_ko": label}


def _rnd(x, d=3):
    return None if x is None else round(x, d)


def build_tabs(eng, t: float) -> dict:
    """major / new / trend rows of the engine at its latest judged snapshot ``t``."""
    cfg = eng.config
    det = eng.detection or {}
    gaps = det.get("gaps", {})
    v = cfg.detect_variant
    w72, w168, w720 = (eng.windows.get((n, v)) for n in ("72h", "168h", "720h"))
    trend = det.get("trend") or {}
    new = det.get("new") or {}
    trend_status = trend.get("status", "waiting") if det else "waiting"
    new_status = new.get("status", "waiting") if det else "waiting"
    act = eng.activity

    def gap(name):
        return gaps.get(name, {}).get("missing_ratio", 0.0)

    def row(key, score, rate, label, g, extra=None):
        outlets = act.outlets(key, int(t)) if act is not None and key in act else None
        r = {"key": key, "name": key[2:], "kind": key[0], "score": round(score, 3), "rate": _rnd(rate),
             "label": label, "label_ko": LABEL_KO_ALL.get(label, label), "gap": round(g, 4),
             "evidence": 0, "outlets": outlets, "approx": False, "dgim": None}
        if extra:
            r.update(extra)
        return r

    def per_kind(items, make):
        out = {}
        for kind, prefix in KINDS.items():
            rows = []
            for it in items:
                if prefix is None or it[0].startswith(prefix):
                    rows.append(make(it))
                    if len(rows) >= TOP_N:
                        break
            out[kind] = rows
        return out

    def trend_of(key, r168):
        r720 = w720.bias_corrected_rate(key, t) if w720 is not None else None
        ratio = smoothed_ratio(r168, r720, cfg.alpha) if r168 is not None and r720 is not None else None
        if trend_status != "ok" or ratio is None:
            return r720, ratio, (trend_status if trend_status not in ("ok", "waiting") else "warming_up")
        return r720, ratio, trend_label(ratio, cfg.trend_factor)

    g168, g720 = gap("168h"), gap("720h")
    major = {k: [] for k in KINDS}
    if w168 is not None and det:
        def major_row(it):
            key, s = it
            r168 = w168.rate_from_score(s, t)
            _, ratio, lab = trend_of(key, r168)
            return row(key, s, r168, lab, g168, {"ratio": _rnd(ratio)})
        major = per_kind(w168.top(w168.top_m), major_row)

    trend_rows = {k: [] for k in KINDS}
    if trend_status == "ok":
        cands = []
        for key, s in w168.top(w168.top_m):
            r168 = w168.rate_from_score(s, t)
            r720, ratio, lab = trend_of(key, r168)
            if r168 is None or r720 is None:
                continue
            cands.append({"key": key, "score": s, "rate": r168, "rate_720h": r720, "ratio": ratio, "label": lab})
        for kind, prefix in KINDS.items():
            sub = [c for c in cands if prefix is None or c["key"].startswith(prefix)]
            trend_rows[kind] = [row(c["key"], c["score"], c["rate"], c["label"], max(g168, g720),
                                    {"ratio": _rnd(c["ratio"]), "rate_720h": _rnd(c["rate_720h"]), "group": grp})
                                for grp, rows in trend_groups(sub, TREND_GROUP_N).items() for c in rows]

    new_rows = {k: [] for k in KINDS}
    top_k = set(eng._prev_new) if new_status == "ok" else set()
    if new_status == "ok":
        g_new = max(gap("72h"), g168)
        new_rows = per_kind([(r["key"], r) for r in eng.new_ranked], lambda it: row(
            it[0], w72.score(it[0], t), it[1]["rate_72h"], "new", g_new,
            {"lift": round(it[1]["lift"], 3), "rate_168h": round(it[1]["rate_168h"], 3),
             "articles_72h": it[1]["articles_72h"], "outlets": it[1]["outlets_72h"], "in_top_k": it[0] in top_k}))

    new_ready = readiness(new_status, new.get("elapsed_days"), cfg.new_warmup_days)
    trend_ready = readiness(trend_status, trend.get("elapsed_days"), cfg.trend_warmup_days)
    return {
        "major": {"window": "168h", **trend_ready, "label_ko": "", "rows": major},
        "new": {"window": "72h", **new_ready, "k": cfg.new_k, "qualified": len(eng.new_ranked) if new_status == "ok" else 0,
                "min_articles": cfg.new_min_articles, "min_outlets": cfg.new_min_outlets, "rows": new_rows},
        "trend": {"window": "168h", **trend_ready, "candidates": w168.top_m if w168 is not None else 0,
                  "factor": cfg.trend_factor, "rows": trend_rows},
    }


def displayed_keys(tabs: dict) -> list[str]:
    return list(dict.fromkeys(r["key"] for tb in tabs.values() for rows in tb["rows"].values() for r in rows))


def scan_articles(root: str, keys, start: float, end: float, limit: int = EVIDENCE_LIMIT) -> dict:
    """One pass over the slim files of [start, end]: per key the article total, the newest ``limit``
    articles and the hourly counts (bins from floor(end/h)-HOURS+1). URLs are de-duplicated."""
    want, cfg = set(keys), GkgConfig()
    first_bin = (int(end) // H - HOURS + 1) * H
    total = Counter()
    newest = {k: deque(maxlen=limit) for k in want}
    hourly = {k: [0] * HOURS for k in want}
    seen_urls: set[str] = set()
    day0 = datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%d")
    day1 = datetime.fromtimestamp(end, timezone.utc).strftime("%Y-%m-%d")
    files = 0
    for day in list_days(root, day0, day1) if os.path.isdir(os.path.join(root, "slim")) else []:
        d = os.path.join(root, "slim", day)
        for name in sorted(n for n in os.listdir(d) if FILE_RE.match(n)):
            files += 1
            with gzip.open(os.path.join(d, name), "rt", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                        ts = ts_to_epoch(rec["ts"])
                    except (ValueError, KeyError, TypeError):
                        continue
                    if ts < start or ts > end:
                        continue
                    ks = [k for k in make_keys(rec, cfg)[0] if k in want]
                    if not ks:
                        continue
                    url = (rec.get("url") or "").strip()
                    if url:
                        if url in seen_urls:
                            continue
                        seen_urls.add(url)
                    a = {"ts": int(ts), "domain": rec.get("domain") or "", "url": url,
                         "title": rec.get("title") or "", "keys": ks}
                    b = (int(ts) - first_bin) // H
                    for k in ks:
                        total[k] += 1
                        newest[k].append(a)
                        if 0 <= b < HOURS:
                            hourly[k][b] += 1
    return {"total": total, "newest": newest, "hourly": hourly, "first_bin": first_bin, "files": files}


def update_history(prev: dict | None, t: int, rates: dict[str, tuple], shown: list[str]) -> dict:
    """Append one point (rates of watched keys at t) to the previous history and trim it to HOURS."""
    hist = prev if isinstance(prev, dict) and isinstance(prev.get("t"), list) else {"t": [], "rates": {}, "shown": {}}
    times = list(hist["t"])
    series = {k: {f: list(v[f]) for f in ("r72", "r168", "r720")} for k, v in hist.get("rates", {}).items()}
    last_shown = dict(hist.get("shown", {}))
    for k in shown:
        last_shown[k] = t
    if times and times[-1] == t:
        times.pop()
        for s in series.values():
            for f in s:
                s[f].pop()
    elif times and times[-1] > t:
        return hist
    times.append(t)
    lo = t - HOURS * H
    last_shown = {k: x for k, x in last_shown.items() if x >= lo}
    for k in last_shown:
        s = series.setdefault(k, {f: [None] * (len(times) - 1) for f in ("r72", "r168", "r720")})
        r = rates.get(k, (None, None, None))
        for f, x in zip(("r72", "r168", "r720"), r):
            s[f].append(_rnd(x, 4))
    keep = [i for i, x in enumerate(times) if x >= lo]
    times = [times[i] for i in keep]
    out = {}
    for k in last_shown:
        s = {f: [series[k][f][i] for i in keep] for f in ("r72", "r168", "r720")}
        if any(x is not None for f in s for x in s[f]):
            out[k] = s
    return {"t": times, "rates": out, "shown": {k: last_shown[k] for k in out}}


def build_snapshot(en_engine, en_root: str, now: float | None = None, prev: dict | None = None) -> dict:
    t_start = time.time()
    now = time.time() if now is None else now
    det = en_engine.detection
    t = int(det["t"]) if det else None
    if t is None:
        tabs = build_tabs(en_engine, now)
        return {"version": SNAPSHOT_VERSION, "built_utc": iso(now), "t": None, "articles": en_engine.articles,
                "tabs": tabs, "evidence": {}, "articles_index": {}, "hourly": None,
                "history": (prev or {}).get("history"), "events": [], "seconds": round(time.time() - t_start, 2)}
    tabs = build_tabs(en_engine, t)
    keys = displayed_keys(tabs)
    end = max(t, int(now))
    scan = scan_articles(en_root, keys, end - HOURS * H, end)
    art_ids: dict[int, int] = {}
    articles = {}
    evidence = {}
    for k in keys:
        ids = []
        for a in reversed(scan["newest"][k]):
            i = art_ids.get(id(a))
            if i is None:
                i = art_ids[id(a)] = len(art_ids) + 1
                articles[str(i)] = {"idx": i, **a}
            ids.append(i)
        evidence[k] = {"total": scan["total"][k], "idx": ids}
    for tb in tabs.values():
        for rows in tb["rows"].values():
            for r in rows:
                r["evidence"] = scan["total"][r["key"]]
    v = en_engine.config.detect_variant
    ws = [en_engine.windows.get((n, v)) for n in ("72h", "168h", "720h")]
    prev_hist = (prev or {}).get("history")
    watch = set(keys) | set((prev_hist or {}).get("shown", {}))
    rates = {k: tuple(w.bias_corrected_rate(k, t) if w is not None else None for w in ws) for k in watch}
    history = update_history(prev_hist, t, rates, keys)
    events = [{**e, "t": int(e["t"])} for e in en_engine.new_events if e["t"] >= t - EVENT_DAYS * D]
    return {"version": SNAPSHOT_VERSION, "built_utc": iso(now), "t": t, "t_utc": iso(t),
            "articles": en_engine.articles, "tabs": tabs, "evidence": evidence, "articles_index": articles,
            "hourly": {"start": scan["first_bin"], "step": H, "counts": scan["hourly"],
                       "files": scan["files"]},
            "history": history, "events": events, "gaps": (det or {}).get("gaps", {}),
            "seconds": round(time.time() - t_start, 2)}


class LiveReader:
    """CacheReader-like read access to one snapshot.json dict (one time point)."""

    evidence_path = None

    def __init__(self, snap: dict) -> None:
        self.snap = snap
        self.t = snap.get("t")
        self.times = [self.t] if self.t is not None else []
        self.meta = {"live": True, "built_utc": snap.get("built_utc")}

    def nearest(self, t=None):
        return self.t

    def snapshot(self, t=None) -> dict:
        s = self.snap
        return {"t": self.t, "articles": s.get("articles", 0), "variant": "exact", "tabs": s["tabs"],
                "gaps": s.get("gaps", {}), "countries": [], "events": []}

    def find_row(self, snap: dict, key: str) -> dict | None:
        for tab in ("new", "trend", "major"):
            rows = snap["tabs"][tab]["rows"]
            for r in rows["all"] + rows["P"] + rows["O"] + rows["L"]:
                if r["key"] == key:
                    return {**r, "tab": tab}
        return None

    def evidence(self, key: str, n_articles: int | None = None, limit: int = 20) -> dict:
        ev = self.snap.get("evidence", {}).get(key)
        if ev is None:
            return {"tracked": False, "articles": [], "total": 0}
        idx = self.snap["articles_index"]
        arts = [{k: idx[str(i)][k] for k in ("idx", "ts", "domain", "url", "title")} for i in ev["idx"][:limit]]
        return {"tracked": True, "total": ev["total"], "window_hours": HOURS, "articles": arts}

    def lookup_articles(self, ids) -> dict[int, dict]:
        idx = self.snap.get("articles_index", {})
        return {i: {k: idx[str(i)][k] for k in ("idx", "ts", "domain", "url", "title")}
                for i in ids if str(i) in idx}

    def series(self, keys: list[str], t=None, start=None) -> dict:
        h = self.snap.get("history") or {"t": [], "rates": {}}
        times = h["t"]
        out = {}
        for k in keys:
            s = h["rates"].get(k)
            s = {f: list(s[f]) for f in ("r72", "r168", "r720")} if s else {f: [None] * len(times) for f in ("r72", "r168", "r720")}
            first = next((times[i] for i in range(len(times)) if s["r168"][i] is not None), None)
            out[k] = {**s, "watched_from": first}
        return {"t": list(times), "series": out}

    def hourly(self, keys: list[str]) -> dict:
        hr = self.snap.get("hourly")
        if not hr:
            return {"start": None, "step": H, "counts": {}}
        return {"start": hr["start"], "step": hr["step"],
                "counts": {k: hr["counts"][k] for k in keys if k in hr["counts"]}}

    def rates_at(self, key: str, t=None) -> dict | None:
        h = self.snap.get("history") or {}
        s = h.get("rates", {}).get(key)
        if not s or not h.get("t") or h["t"][-1] != self.t:
            return None
        return {f: s[f][-1] for f in ("r72", "r168", "r720")}

    def key_events(self, key: str, t=None) -> list[dict]:
        return [{k: e.get(k) for k in ("t", "kind", "rank", "lift")} for e in self.snap.get("events", [])
                if e["key"] == key]

    def cooccurring(self, key: str, n_articles=None, limit: int = 12) -> dict:
        """Other displayed keys and outlets among the key's evidence articles (newest 20 only)."""
        ev = self.snap.get("evidence", {}).get(key)
        if not ev:
            return {"keys": [], "domains": [], "articles": 0}
        arts = [self.snap["articles_index"][str(i)] for i in ev["idx"]]
        keys = Counter(k for a in arts for k in a["keys"] if k != key)
        doms = Counter(a["domain"] for a in arts if a["domain"])
        return {"keys": sorted(keys.items(), key=lambda x: (-x[1], x[0]))[:limit],
                "domains": sorted(doms.items(), key=lambda x: (-x[1], x[0]))[:8], "articles": len(arts)}


def demo_snapshot(now: float | None = None) -> dict:
    """Made-up snapshot for app_gkg.py --live --demo (new issues ok, rising/steady/cooling ok). Not real data."""
    now = int(time.time() if now is None else now)
    t = now - now % H
    kinds = {"P": "demo person", "O": "demo agency", "L": "demo city"}

    def row(key, i, **extra):
        r = {"key": key, "name": key[2:], "kind": key[0], "score": round(50.0 / i, 3), "rate": round(9.0 / i, 3),
             "label": extra.pop("label", "new"), "gap": 0.0, "evidence": 30 - i, "outlets": 8 - i % 4,
             "approx": False, "dgim": None, **extra}
        r["label_ko"] = LABEL_KO_ALL.get(r["label"], r["label"])
        return r

    new_rows = {k: [] for k in KINDS}
    trend_rows = {k: [] for k in KINDS}
    major = {k: [] for k in KINDS}
    for kind, base in kinds.items():
        for i in range(1, 6):
            key = f"{kind}:{base} {i}"
            new_rows[kind].append(row(key, i, lift=round(6.0 / i + 1, 3), rate_168h=round(2.0 / i, 3),
                                      articles_72h=120 // i, outlets=8 if i < 3 else 5, in_top_k=i <= 3))
            major[kind].append(row(key, i, label="steady", ratio=1.0))
        for grp, lab, ratio in (("rising", "rising", 2.4), ("cooling", "cooling", 0.5), ("steady", "steady", 1.0)):
            for i in range(1, 4):
                trend_rows[kind].append(row(f"{kind}:{base} {grp} {i}", i, label=lab, group=grp,
                                            ratio=round(ratio + (0.3 if lab == "rising" else -0.05) * (3 - i), 3),
                                            rate_720h=round(3.0 / i, 3)))
    for d in (new_rows, trend_rows, major):
        d["all"] = sorted([r for k in ("P", "O", "L") for r in d[k]], key=lambda r: -r["score"])[:TOP_N]
    trend_rows["all"] = [r for g in ("rising", "cooling", "steady") for r in
                         [x for k in ("P", "O", "L") for x in trend_rows[k] if x["group"] == g][:TREND_GROUP_N]]
    tabs = {"major": {"window": "168h", **readiness("ok", 25.0, 21.0), "rows": major},
            "new": {"window": "72h", **readiness("ok", 25.0, 7.0), "k": 10, "qualified": 15,
                    "min_articles": 20, "min_outlets": 5, "rows": new_rows},
            "trend": {"window": "168h", **readiness("ok", 25.0, 21.0), "candidates": 2000, "factor": 1.5,
                      "rows": trend_rows}}
    keys = displayed_keys(tabs)
    articles, evidence, hourly = {}, {}, {}
    for j, k in enumerate(keys):
        ids = []
        for n in range(3):
            i = len(articles) + 1
            articles[str(i)] = {"idx": i, "ts": t - (n * 5 + j) * 600, "domain": "example.com",
                                "url": f"https://example.com/demo/{i}", "title": f"DEMO 예시 기사 {i} ({k[2:]})",
                                "keys": [k, keys[(j + 1) % len(keys)]]}
            ids.append(i)
        evidence[k] = {"total": 30, "idx": ids}
        hourly[k] = [max(0, int(6 + 5 * math.sin((h + j) / 9.0) + (h > 140) * (j % 7))) for h in range(HOURS)]
    times = [t - (47 - i) * H for i in range(48)]
    rates = {k: {"r72": [round(3 + math.sin(i / 6 + j), 3) for i in range(48)],
                 "r168": [round(2.5 + 0.5 * math.sin(i / 10 + j), 3) for i in range(48)],
                 "r720": [round(2.0, 3)] * 48} for j, k in enumerate(keys)}
    events = [{"t": t - (j + 1) * 5 * H, "key": k, "kind": "first", "rank": j % 10 + 1, "lift": 3.0}
              for j, k in enumerate(keys[:6])]
    return {"version": SNAPSHOT_VERSION, "built_utc": iso(now), "t": t, "t_utc": iso(t), "articles": 1_234_567,
            "tabs": tabs, "evidence": evidence, "articles_index": articles,
            "hourly": {"start": (t // H - HOURS + 1) * H, "step": H, "counts": hourly, "files": 0},
            "history": {"t": times, "rates": rates, "shown": {k: t for k in keys}}, "events": events,
            "gaps": {}, "seconds": 0.0, "demo": True}
