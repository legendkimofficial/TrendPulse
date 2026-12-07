"""Korean search term + Google News RSS recheck for events with no Korean coverage (step 9).

For display cards only: the result never changes the L2 class of an event (gkg_gap rows are
not modified; results are returned and saved separately).

Korean search term (KoreanTerms)
  key "P:<name>" / "O:<name>" / "L:<name>"; places use the part before the first comma
  ("L:sendai, miyagi, japan" -> "sendai"). Wikidata wbsearchentities (language en, 1 result)
  -> wbgetentities labels -> the ko label; without a result or a ko label the English name is
  the term. Successful lookups are cached in a JSON file (same English name is never asked
  again); failed lookups are not cached (retried next run) and use the English name.
  HTTP 429 / 5xx from Wikidata: wait Retry-After seconds (else 2, 4, 8 s) and retry, at most 3 times.
  Limit: the first search result may be a different entity with the same name ("new york" ->
  the state, ko label 뉴욕주; "washington" -> 워싱턴주); GKG person names that are really places
  ("P:los angeles") get the place's label. The term is shown on the card so this can be seen.

Recheck (Rechecker)
  https://news.google.com/rss/search?q="<term>" after:YYYY-MM-DD before:YYYY-MM-DD&hl=ko&gl=KR&ceid=KR:ko
  Tested 2026-11-30 (4 queries, windows from 2026-10-01 to 2026-11-25): the feed honours
  after:/before:, but the day boundaries are US Pacific midnights (07:00/08:00 UTC). The query
  therefore asks for one extra day on each side (after = UTC date of the window start - 1 day,
  before = UTC date of the window end + 1 day) and items are then filtered exactly: pubDate in
  [surge_time - 24h, surge_time + 7d] are counted (title, source, link kept). This replaced
  "when:7d", which counts back from the time of the request and could not see older windows.
  Only events of class none_within_7d, the event's first key (keys are ordered by surge time),
  at most max_events per run, pause seconds between HTTP calls. Results are cached per
  (key, surge_time) - not per event or card number, which can change between runs (entries made
  with the old "version|event id|key|surge" form are found once and copied, see _wiki_cached);
  a failure gives status "check_failed" (not cached).
  The feed returns at most 100 items: count_label is "100+" when the count reaches 100 and
  "<n>+" when the feed was full (more items may exist).

LLM Korean terms first (step 14)
  With ``llm`` (trendpulse.gkg_llm.CardLlm) and the event row's ``sources`` (representative English
  titles), the event is first given 1-3 LLM Korean terms. Each term is one query WITHOUT double quotes
  (a multi-word Korean phrase rarely occurs verbatim; unquoted, Google News needs all its words), same
  after/before window and exact pubDate filter; the count is the union of the items (by link).
  Cached per (key, surge_time, terms) under "llm-terms-1". Without valid LLM terms (no key, call
  failed, broken answer) the Wikidata term above is used, and an event waiting for its LLM terms
  (run limit or time budget) keeps showing its cached Wikidata result.

Demo on the development streams (top en keys by articles, 4 persons + 3 organizations + 3 places;
these are not events, so a fixed demo surge time is used and recorded):
  python -m trendpulse.gkg_recheck --start 2026-11-27 --end 2026-11-29 --surge 2026-11-28T00:00:00
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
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


class TimeBudgetExceeded(Exception):
    """The recheck's time budget is used up; the remaining events are left for the next run."""


class _Http:
    """fetch with a pause between calls (shared by the term lookup and the RSS recheck).
    With ``deadline`` set (epoch seconds), no call or wait starts that would pass it."""

    def __init__(self, fetch, sleep, pause: float, clock=time.time) -> None:
        self.fetch, self.sleep, self.pause, self.clock = fetch, sleep, pause, clock
        self.calls = 0
        self.deadline: float | None = None

    def wait(self, seconds: float) -> None:
        if self.deadline is not None and self.clock() + seconds >= self.deadline:
            raise TimeBudgetExceeded(f"waiting {seconds:.0f} s would pass the time budget")
        self.sleep(seconds)

    def __call__(self, url: str) -> bytes:
        if self.calls:
            self.wait(self.pause)
        if self.deadline is not None and self.clock() >= self.deadline:
            raise TimeBudgetExceeded("time budget used up")
        self.calls += 1
        return self.fetch(url)


RETRY_WAITS = (2.0, 4.0, 8.0)
RETRY_AFTER_MAX = 20.0      # a longer Retry-After is not waited for (the lookup fails, retried next run)
BUDGET_SECONDS = 180.0      # all rechecks of one run
ZERO_REFRESH_SECONDS = 6 * 3600   # a cached count of 0 whose window was still open is searched again
                                  # after this (the card status is v3: 0 -> 미보도 추정 must not freeze)


def retry_after(err) -> float | None:
    try:
        v = err.headers.get("Retry-After") if err.headers is not None else None
        return max(0.0, float(v)) if v is not None else None
    except (TypeError, ValueError):
        return None                                      # HTTP-date form: use the default wait


class KoreanTerms:
    def __init__(self, cache_path: str, http) -> None:
        self.cache = JsonCache(cache_path)
        self.http = http
        self.retries = 0

    def _get(self, url: str) -> bytes:
        """Wikidata call; 429 / 5xx -> wait (Retry-After, else 2, 4, 8 s) and retry, at most 3 times."""
        for attempt in range(len(RETRY_WAITS) + 1):
            try:
                return self.http(url)
            except urllib.error.HTTPError as e:
                if not (e.code == 429 or 500 <= e.code < 600) or attempt == len(RETRY_WAITS):
                    raise
                wait = retry_after(e)
                if wait is not None and wait > RETRY_AFTER_MAX:
                    raise
                self.http.wait(RETRY_WAITS[attempt] if wait is None else wait)
                self.retries += 1
        raise AssertionError("unreachable")

    def term(self, english: str) -> dict:
        ck = english.lower()
        got = self.cache.get(ck)
        if got is not None:
            return dict(got, cached=True)
        try:
            q = urllib.parse.urlencode({"action": "wbsearchentities", "search": english, "language": "en",
                                        "uselang": "en", "type": "item", "limit": 1, "format": "json"})
            hits = json.loads(self._get(f"{WIKIDATA}?{q}")).get("search") or []
            if not hits:
                res = {"english": english, "qid": None, "ko_label": None, "term": english, "source": "no_entity"}
            else:
                qid = hits[0]["id"]
                q = urllib.parse.urlencode({"action": "wbgetentities", "ids": qid, "props": "labels",
                                            "languages": "ko", "format": "json"})
                labels = json.loads(self._get(f"{WIKIDATA}?{q}"))["entities"][qid].get("labels", {})
                ko = (labels.get("ko") or {}).get("value")
                res = {"english": english, "qid": qid, "ko_label": ko, "term": ko or english,
                       "source": "wikidata_ko" if ko else "no_ko_label"}
        except TimeBudgetExceeded:
            raise
        except Exception as e:  # noqa: BLE001 - any failure: English name, not cached
            return {"english": english, "qid": None, "ko_label": None, "term": english,
                    "source": "lookup_failed", "error": str(e)[:200], "cached": False}
        self.cache.set(ck, res)
        return dict(res, cached=False)


def _utc_date(ts: float):
    return datetime.fromtimestamp(ts, timezone.utc).date()


def rss_url(term: str, lo: float, hi: float, quote: bool = True) -> str:
    after = _utc_date(lo) - timedelta(days=1)
    before = _utc_date(hi) + timedelta(days=1)
    q = (f'"{term}"' if quote else term) + f" after:{after} before:{before}"
    return RSS + "?" + urllib.parse.urlencode({"q": q, "hl": "ko", "gl": "KR", "ceid": "KR:ko"})


RSS_QUERY_VERSION = "after-before-1"     # cache entries made with another query form are ignored
LLM_QUERY_VERSION = "llm-terms-1"        # LLM terms: one unquoted query per term, union of the items


def llm_cache_key(key: str, surge_time: float, terms: list[str]) -> str:
    return f"{LLM_QUERY_VERSION}|{key}|{surge_time}|" + " / ".join(terms)


def rss_cache_key(key: str, surge_time: float) -> str:
    """Wikidata-term search cache key: the key name and its surge time only (2026-12-01; was
    version|event id|key|surge, and event ids were renumbered at every card build)."""
    return f"{RSS_QUERY_VERSION}|{key}|{surge_time}"


def count_label(count: int, feed_items: int) -> str:
    if count >= 100:
        return "100+"
    return f"{count}+" if feed_items >= 100 else str(count)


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


def recheck_term(term: str, surge_time: float, http, now: float, quote: bool = True) -> dict:
    lo, hi = surge_time - D, surge_time + 7 * D
    url = rss_url(term, lo, hi, quote)
    try:
        items = parse_rss(http(url))
    except TimeBudgetExceeded:
        raise
    except Exception as e:  # noqa: BLE001
        return {"status": "check_failed", "query_url": url, "error": str(e)[:200]}
    inside = [i for i in items if i["pub_ts"] is not None and lo <= i["pub_ts"] <= hi]
    inside.sort(key=lambda i: i["pub_ts"])
    return {"status": "ok", "query_url": url, "feed_items": len(items), "feed_capped": len(items) >= 100,
            "count": len(inside), "count_label": count_label(len(inside), len(items)), "articles": inside,
            "window": [lo, hi], "window_open": hi > now, "checked_at": now}


def recheck_terms(terms: list[str], surge_time: float, http, now: float) -> dict:
    """LLM terms: one unquoted query per term (Google News: all words, any order), same after/before
    window and exact pubDate filter as recheck_term; articles are the union by link (else title).
    status ok if every query worked; check_failed (not cached) if any failed."""
    per, seen, arts = [], set(), []
    for t in terms:
        r = recheck_term(t, surge_time, http, now, quote=False)
        per.append({"term": t, **{k: r.get(k) for k in ("status", "query_url", "feed_items", "count", "error")}})
        if r["status"] != "ok":
            return {"status": "check_failed", "per_term": per, "error": r.get("error"), "query_url": r["query_url"]}
        for a in r["articles"]:
            ident = a["link"] or a["title"]
            if ident not in seen:
                seen.add(ident)
                arts.append(a)
    arts.sort(key=lambda i: i["pub_ts"])
    full = any((p["feed_items"] or 0) >= 100 for p in per)
    lo, hi = surge_time - D, surge_time + 7 * D
    return {"status": "ok", "query_url": per[0]["query_url"], "per_term": per,
            "feed_items": max(p["feed_items"] or 0 for p in per), "feed_capped": full, "count": len(arts),
            "count_label": count_label(len(arts), 100 if full else 0), "articles": arts,
            "window": [lo, hi], "window_open": hi > now, "checked_at": now}


class Rechecker:
    def __init__(self, cache_dir: str, fetch=http_get, sleep=time.sleep, pause: float = 1.0,
                 max_events: int = 50, clock=time.time, budget_seconds: float = BUDGET_SECONDS, llm=None) -> None:
        self.llm = llm      # trendpulse.gkg_llm.CardLlm or None: its Korean terms are tried first
        self.http = _Http(fetch, sleep, pause, clock)
        self.budget = budget_seconds
        self.terms = KoreanTerms(os.path.join(cache_dir, "wikidata_ko_terms.json"), self.http)
        self.cache = JsonCache(os.path.join(cache_dir, "rss_recheck.json"))
        self.max_events, self.clock = max_events, clock

    def _llm_key(self, row: dict | None, call: bool) -> tuple[str | None, dict | None]:
        """(RSS cache key, LLM term result) when the LLM has (or, with ``call``, now gives) valid terms."""
        if self.llm is None or row is None:
            return None, None
        if call:
            lt = self.llm.korean_terms(row["keys"], row["surge_time"], row.get("sources") or [])
        else:
            lt = self.llm.cached_terms(row["keys"], row["surge_time"])
        if lt and lt.get("status") == "ok":
            return llm_cache_key(row["keys"][0], row["surge_time"], lt["terms"]), lt
        return None, lt

    def _wiki_cached(self, key: str, surge_time: float) -> dict | None:
        """A fresh cached Wikidata-term result of (key, surge_time). Open-window zero counts expire
        just like LLM-term results. Old event-id cache keys are migrated on their first lookup."""
        got = self.cache.get(rss_cache_key(key, surge_time))
        if got is not None:
            return self._fresh(got)
        head, tail = f"{RSS_QUERY_VERSION}|", f"|{key}|{surge_time}"
        for k, v in list(self.cache.data.items()):
            if k.startswith(head) and k.endswith(tail) and k.count("|") == 3 + key.count("|"):
                self.cache.set(rss_cache_key(key, surge_time), v)
                return self._fresh(v)
        return None

    def check_key(self, key: str, surge_time: float, row_id: str | None = None, row: dict | None = None) -> dict:
        """Google News count for the event. With an LLM and the event ``row`` (keys, surge_time, sources),
        the LLM Korean terms are used first; without valid LLM terms, the Wikidata term (as before).
        ``row_id`` is not part of any cache key (kept for callers)."""
        ck, lt = self._llm_key(row, call=True)
        if ck is not None:
            got = self._fresh(self.cache.get(ck))
            if got is not None:
                return dict(got, cached=True)
            res = {"key": key, "english": english_name(key), "term": " / ".join(lt["terms"]), "terms": lt["terms"],
                   "term_source": "llm", "llm_model": lt.get("model"), "qid": None,
                   **recheck_terms(lt["terms"], surge_time, self.http, self.clock())}
            if res["status"] == "ok":
                self.cache.set(ck, res)
            return dict(res, cached=False)
        llm_note = None if lt is None else {"status": lt.get("status"), "error": lt.get("error")}
        ck = rss_cache_key(key, surge_time)
        got = self._wiki_cached(key, surge_time)
        if got is not None:
            return dict(got, cached=True, llm_fallback=llm_note)
        t = self.terms.term(english_name(key))
        res = {"key": key, "english": t["english"], "term": t["term"], "term_source": t["source"], "qid": t["qid"],
               **recheck_term(t["term"], surge_time, self.http, self.clock())}
        if res["status"] == "ok":
            self.cache.set(ck, res)
        return dict(res, cached=False, llm_fallback=llm_note)

    def _fresh(self, got: dict | None) -> dict | None:
        """``got`` unless it is a zero count checked while the window was open, more than
        ZERO_REFRESH_SECONDS ago (then None: search again)."""
        if got is None or got.get("count") or not got.get("window_open"):
            return got
        if self.clock() - (got.get("checked_at") or 0) > ZERO_REFRESH_SECONDS:
            return None
        return got

    def _done(self, r: dict) -> dict | None:
        """The cached result this event would show without new work, or None if work is needed. With an
        LLM, an event whose LLM terms were never asked needs work even if a Wikidata result is cached."""
        key = r["keys"][0]
        wiki = self._wiki_cached(key, r["surge_time"])
        if self.llm is None:
            return wiki
        ck, lt = self._llm_key(r, call=False)
        if ck is not None:
            return self._fresh(self.cache.get(ck))
        if lt is not None and lt.get("status") == "invalid":     # LLM answered, no usable term: Wikidata
            return wiki
        return None

    def run(self, rows: list[dict], all_classes: bool = False) -> dict:
        """{event_id: result} for none_within_7d rows, or every row with ``all_classes`` (the v3 card
        status; rows are checked in the given order and not modified). All HTTP work of the run
        shares one time budget (budget_seconds); once it is used up, events without a cached result get
        status "not_checked_time" (shown as "다음 실행에서 확인") and are checked on a later run."""
        out, done = {}, 0
        self.http.deadline = self.clock() + self.budget if self.budget is not None else None
        out_of_time = False
        try:
            for r in rows:
                if (not all_classes and r.get("class") != "none_within_7d") or not r.get("keys"):
                    continue
                key = r["keys"][0]
                cached = self._done(r) is not None
                # an event still waiting for its LLM terms keeps showing its Wikidata result, if any
                wiki = self._wiki_cached(key, r["surge_time"])
                wait = (lambda st: dict(wiki, cached=True, waiting=st) if wiki is not None
                        else {"key": key, "status": st})
                if not cached and out_of_time:
                    out[r["event_id"]] = wait("not_checked_time")
                    continue
                if not cached and done >= self.max_events:
                    out[r["event_id"]] = wait("not_checked_limit")
                    continue
                try:
                    res = self.check_key(key, r["surge_time"], r["event_id"], r)
                except TimeBudgetExceeded:
                    out_of_time = True
                    out[r["event_id"]] = wait("not_checked_time")
                    continue
                if not res.get("cached"):
                    done += 1
                out[r["event_id"]] = res
        finally:
            self.http.deadline = None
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
                   "count_label", "query_url", "cached")},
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
              f"{str(r['count_label']):>13} ({r['feed_items']}) {r['status']}")
    print(f"{rc.http.calls} HTTP calls, {report['seconds']} s; saved {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
