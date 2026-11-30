"""Korean search term + Google News RSS recheck for events with no Korean coverage (step 9).

For display cards only: the result never changes the L2 class of an event (gkg_gap rows are
not modified; results are returned and saved separately).

Korean search term (KoreanTerms)
  key "P:<name>" / "O:<name>" / "L:<name>"; places use the part before the first comma
  ("L:sendai, miyagi, japan" -> "sendai"). Wikidata wbsearchentities (language en, 1 result)
  -> wbgetentities labels -> the ko label; without a result or a ko label the English name is
  the term. Successful lookups are cached in a JSON file (same English name is never asked
  again); failed lookups are not cached (retried next run) and use the English name.

Recheck (Rechecker)
  https://news.google.com/rss/search?q="<term>" when:7d&hl=ko&gl=KR&ceid=KR:ko
  Items whose pubDate is in [surge_time - 24h, surge_time + 7d] are counted (title, source,
  link kept). Only events of class none_within_7d, the event's first key (keys are ordered by
  surge time), at most max_events per run, pause seconds between HTTP calls. Results are cached
  per (event id, key, surge_time); a failure gives status "check_failed" (not cached).
  Limits: the feed returns at most 100 items, and "when:7d" counts back from the time of the
  request, not from surge_time, so a window that ended more than 7 days before the request
  cannot be seen (flagged as window_before_feed).

Demo on the development streams (top en keys by articles, 4 persons + 3 organizations + 3 places;
these are not events, so a fixed demo surge time is used and recorded):
  python -m trendpulse.gkg_recheck --start 2026-11-27 --end 2026-11-29 --surge 2026-11-28T00:00:00
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

UA = "TrendPulse-course-project/1.0 (research prototype; python urllib)"
WIKIDATA = "https://www.wikidata.org/w/api.php"
RSS = "https://news.google.com/rss/search"
H, D = 3600, 86400


def http_get(url: str, timeout: float = 20.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


class JsonCache:
    def __init__(self, path: str) -> None:
        self.path = path
        self.data: dict = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)

    def get(self, k):
        return self.data.get(k)

    def set(self, k, v) -> None:
        self.data[k] = v
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)


def english_name(key: str) -> str:
    kind, _, name = key.partition(":")
    name = name.strip()
    return name.split(",")[0].strip() if kind == "L" else name


class _Http:
    """fetch with a pause between calls (shared by the term lookup and the RSS recheck)."""

    def __init__(self, fetch, sleep, pause: float) -> None:
        self.fetch, self.sleep, self.pause = fetch, sleep, pause
        self.calls = 0

    def __call__(self, url: str) -> bytes:
        if self.calls:
            self.sleep(self.pause)
        self.calls += 1
        return self.fetch(url)


class KoreanTerms:
    def __init__(self, cache_path: str, http) -> None:
        self.cache = JsonCache(cache_path)
        self.http = http

    def term(self, english: str) -> dict:
        ck = english.lower()
        got = self.cache.get(ck)
        if got is not None:
            return dict(got, cached=True)
        try:
            q = urllib.parse.urlencode({"action": "wbsearchentities", "search": english, "language": "en",
                                        "uselang": "en", "type": "item", "limit": 1, "format": "json"})
            hits = json.loads(self.http(f"{WIKIDATA}?{q}")).get("search") or []
            if not hits:
                res = {"english": english, "qid": None, "ko_label": None, "term": english, "source": "no_entity"}
            else:
                qid = hits[0]["id"]
                q = urllib.parse.urlencode({"action": "wbgetentities", "ids": qid, "props": "labels",
                                            "languages": "ko", "format": "json"})
                labels = json.loads(self.http(f"{WIKIDATA}?{q}"))["entities"][qid].get("labels", {})
                ko = (labels.get("ko") or {}).get("value")
                res = {"english": english, "qid": qid, "ko_label": ko, "term": ko or english,
                       "source": "wikidata_ko" if ko else "no_ko_label"}
        except Exception as e:  # noqa: BLE001 - any failure: English name, not cached
            return {"english": english, "qid": None, "ko_label": None, "term": english,
                    "source": "lookup_failed", "error": str(e)[:200], "cached": False}
        self.cache.set(ck, res)
        return dict(res, cached=False)


def rss_url(term: str) -> str:
    return RSS + "?" + urllib.parse.urlencode({"q": f'"{term}" when:7d', "hl": "ko", "gl": "KR", "ceid": "KR:ko"})


def parse_rss(body: bytes) -> list[dict]:
    root = ET.fromstring(body)
    out = []
    for it in root.findall("./channel/item"):
        src = it.find("source")
        pub = it.findtext("pubDate")
        try:
            ts = parsedate_to_datetime(pub).timestamp() if pub else None
        except (TypeError, ValueError):
            ts = None
        out.append({"title": it.findtext("title") or "", "link": it.findtext("link") or "", "pub_ts": ts,
                    "source": src.text if src is not None else None,
                    "source_url": src.get("url") if src is not None else None})
    return out


def recheck_term(term: str, surge_time: float, http, now: float) -> dict:
    url = rss_url(term)
    try:
        items = parse_rss(http(url))
    except Exception as e:  # noqa: BLE001
        return {"status": "check_failed", "query_url": url, "error": str(e)[:200]}
    lo, hi = surge_time - D, surge_time + 7 * D
    inside = [i for i in items if i["pub_ts"] is not None and lo <= i["pub_ts"] <= hi]
    inside.sort(key=lambda i: i["pub_ts"])
    return {"status": "ok", "query_url": url, "feed_items": len(items), "feed_capped": len(items) >= 100,
            "count": len(inside), "articles": inside, "window": [lo, hi],
            "window_before_feed": hi < now - 7 * D, "checked_at": now}


class Rechecker:
    def __init__(self, cache_dir: str, fetch=http_get, sleep=time.sleep, pause: float = 1.0,
                 max_events: int = 50, clock=time.time) -> None:
        self.http = _Http(fetch, sleep, pause)
        self.terms = KoreanTerms(os.path.join(cache_dir, "wikidata_ko_terms.json"), self.http)
        self.cache = JsonCache(os.path.join(cache_dir, "rss_recheck.json"))
        self.max_events, self.clock = max_events, clock

    def check_key(self, key: str, surge_time: float, cache_id: str) -> dict:
        ck = f"{cache_id}|{key}|{surge_time}"
        got = self.cache.get(ck)
        if got is not None:
            return dict(got, cached=True)
        t = self.terms.term(english_name(key))
        res = {"key": key, "english": t["english"], "term": t["term"], "term_source": t["source"], "qid": t["qid"],
               **recheck_term(t["term"], surge_time, self.http, self.clock())}
        if res["status"] == "ok":
            self.cache.set(ck, res)
        return dict(res, cached=False)

    def run(self, rows: list[dict]) -> dict:
        """{event_id: result} for none_within_7d rows (rows are not modified)."""
        out, done = {}, 0
        for r in rows:
            if r.get("class") != "none_within_7d" or not r.get("keys"):
                continue
            key = r["keys"][0]
            ck = f"{r['event_id']}|{key}|{r['surge_time']}"
            if self.cache.get(ck) is None and done >= self.max_events:
                out[r["event_id"]] = {"key": key, "status": "not_checked_limit"}
                continue
            res = self.check_key(key, r["surge_time"], r["event_id"])
            if not res.get("cached"):
                done += 1
            out[r["event_id"]] = res
        return out


def main() -> int:
    import argparse
    import hashlib
    import sys
    from datetime import datetime, timezone
    from trendpulse.gkg_match import REPO_ROOT, key_counts

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--surge", required=True, help="demo surge time, UTC ISO (keys are not events)")
    ap.add_argument("--mix", default="P:4,O:3,L:3")
    ap.add_argument("--live", default=os.path.join(REPO_ROOT, "data", "gdelt_live"))
    ap.add_argument("--cache", default=os.path.join(REPO_ROOT, "data", "gdelt_live", "recheck"))
    ap.add_argument("--results", default=os.path.join(REPO_ROOT, "experiments", "results", "gkg", "live"))
    args = ap.parse_args()

    counts, info = key_counts(os.path.join(args.live, "en"), args.start, args.end)
    picks = []
    for part in args.mix.split(","):
        kind, n = part.split(":")
        ranked = sorted((k for k in counts if k.startswith(kind + ":")), key=lambda k: (-counts[k], k))
        picks += ranked[:int(n)]
    surge = datetime.fromisoformat(args.surge).replace(tzinfo=timezone.utc).timestamp()
    rows = [{"event_id": f"DEV{i:02d}", "keys": [k], "surge_time": surge, "class": "none_within_7d"}
            for i, k in enumerate(picks, 1)]
    t0 = time.time()
    rc = Rechecker(args.cache)
    out = rc.run(rows)
    report = {
        "command": " ".join([os.path.basename(sys.executable), "-m", "trendpulse.gkg_recheck"] + sys.argv[1:]),
        "run_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "note": "demo only: dev-data top keys are not events; surge time fixed by --surge; L2 classes untouched",
        "range": [args.start, args.end], "input": info, "demo_surge_utc": args.surge, "mix": args.mix,
        "user_agent": UA, "http_calls": rc.http.calls, "seconds": round(time.time() - t0, 1),
        "rows": [{"key": k, "en_articles": counts[k], **{x: out[r["event_id"]].get(x) for x in
                  ("english", "term", "term_source", "qid", "status", "feed_items", "feed_capped", "count",
                   "window_before_feed", "query_url", "cached")},
                  "articles": [{**a, "pub_utc": datetime.fromtimestamp(a["pub_ts"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
                               for a in out[r["event_id"]].get("articles", [])[:5]]}
                 for k, r in zip(picks, rows)],
    }
    os.makedirs(args.results, exist_ok=True)
    path = os.path.join(args.results, f"recheck_dev_top10_{args.start}_{args.end}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"{'key':<42} {'en art':>7}  {'search term':<22} {'source':<12} {'RSS in window':>13} (feed)")
    for r in report["rows"]:
        print(f"{r['key'][:42]:<42} {r['en_articles']:>7,}  {str(r['term'])[:22]:<22} {r['term_source']:<12} "
              f"{str(r['count']):>13} ({r['feed_items']}{'+' if r['feed_capped'] else ''}) {r['status']}")
    print(f"{rc.http.calls} HTTP calls, {report['seconds']} s; saved {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
