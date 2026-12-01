"""Solar (Upstage) for the live cards: Korean search terms and Korean card summaries (step 14).

Key and model come from the environment only: UPSTAGE_API_KEY, UPSTAGE_MODEL (default solar-pro2),
UPSTAGE_BASE_URL (default https://api.upstage.ai/v1). The key is sent in the Authorization header
and is never printed, logged or written to a file (every logged text is also scrubbed of it).

Calls (SolarClient)
  POST {base}/chat/completions, temperature 0, timeout 20 s. One client per purpose per run, each with
  at most max_calls (50) calls and a time budget (budget_seconds); after max_failures (3) transport
  failures in a row the client stops calling for the rest of the run. Every attempt is appended to
  <live>/llm/llm_log.jsonl: time, purpose, event, provider, model, host, prompt messages, response
  text, status, error, seconds.

Korean search terms (korean_terms)
  Input: the event's key names + up to 5 representative English titles (representative_articles:
  the event's articles in time order, first 5 with a URL and a title not seen before). Output: JSON
  {"terms": [1-3 Korean search terms]}; a term must contain Hangul, at most 40 characters, at most 3
  kept. A valid answer is cached in <live>/llm/llm_terms.json by event identity (first key + surge
  time), so an event is never asked twice. Broken JSON / no valid term is cached as "invalid" too (the
  same input would give the same answer); a transport failure or timeout is not cached (asked again on
  a later run). Without a valid term the recheck uses the Wikidata term (trendpulse/gkg_recheck.py).

Card summary (card_summary)
  Input: the same numbered English titles [1]..[n]. Output: JSON {"title": Korean title (1 line),
  "summary": [2 Korean lines]}, each summary line citing title numbers as [1] or [2][3]. The answer
  is dropped (offline summary shown instead) when the JSON is broken, a field is missing, a summary
  line has no citation, or any cited number is not one of 1..n. Cached per (event, titles) like the
  terms; a rejected answer is cached as rejected.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
from datetime import datetime, timezone

from trendpulse.agent import DEFAULT_BASE_URL, DEFAULT_MODEL, _post

TIMEOUT = 20.0
MAX_CALLS = 50
BUDGET_SECONDS = 150.0
MAX_FAILURES = 3
N_TITLES = 5
TERMS_VERSION = "terms-1"
SUMMARY_VERSION = "summary-1"
PROVIDER_LABEL = "Solar"
HANGUL = re.compile(r"[가-힣]")
CITE = re.compile(r"\[(\d+)\]")

TERMS_SYSTEM = """너는 해외 사건이 한국 언론에 보도됐는지 찾기 위한 한국어 뉴스 검색어를 만든다.
입력: 사건의 키 이름(인물 P:, 기관 O:, 장소 L:)과 그 사건의 영어 기사 제목들.
규칙:
1. 한국 기사가 이 사건을 다뤘다면 제목·본문에 쓸 한국어 표현으로 검색어 1~3개를 만든다.
2. 각 검색어는 2~4 단어. 장소·인물·기관은 한국 언론의 한글 표기로 쓰고, 사건 종류(예: 총기난사, 산불, 선거, 파업)를 넣는다.
   예: "폴란드 크라쿠프 총기난사"
3. 제목에 없는 사실은 넣지 않는다. 가장 구체적인 검색어를 먼저 쓴다.
4. 출력은 JSON 하나만: {"terms": ["검색어1", "검색어2"]}"""

SUMMARY_SYSTEM = """너는 해외 뉴스 카드를 한국어로 요약한다. 근거는 번호가 붙은 영어 기사 제목뿐이다.
규칙:
1. 한국어 제목 1줄(40자 이내)과 요약 2줄을 쓴다.
2. 요약 각 줄 끝에 근거로 쓴 제목 번호를 [1] 또는 [2][3]처럼 붙인다. 주어진 번호만 쓴다.
3. 제목에 없는 사실(숫자, 원인, 결과)은 지어내지 않는다.
4. 출력은 JSON 하나만: {"title": "한국어 제목", "summary": ["첫 줄 [1]", "둘째 줄 [2]"]}"""


def now_iso(t: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if t is None else t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def solar_config(env=None) -> dict | None:
    """{"key", "base", "model"} from UPSTAGE_*; None without UPSTAGE_API_KEY. Keep the result private."""
    env = os.environ if env is None else env
    key = env.get("UPSTAGE_API_KEY", "").strip()
    if not key:
        return None
    return {"key": key, "base": (env.get("UPSTAGE_BASE_URL", "").strip() or DEFAULT_BASE_URL).rstrip("/"),
            "model": env.get("UPSTAGE_MODEL", "").strip() or DEFAULT_MODEL}


def leftover_llm_vars(env=None) -> list[str]:
    """Names (never values) of LLM_* variables still set; trendpulse/gkg_agent.py would prefer them."""
    env = os.environ if env is None else env
    return sorted(k for k, v in env.items() if k.upper().startswith("LLM_") and str(v).strip())


def host_of(base: str) -> str:
    u = urllib.parse.urlsplit(base)
    return f"{u.scheme}://{u.hostname}" if u.hostname else ""


def scrub(text, secret: str | None):
    """``text`` with ``secret`` replaced by ***, recursively for dicts and lists."""
    if not secret:
        return text
    if isinstance(text, str):
        return text.replace(secret, "***")
    if isinstance(text, list):
        return [scrub(x, secret) for x in text]
    if isinstance(text, dict):
        return {k: scrub(v, secret) for k, v in text.items()}
    return text


def http_error_message(exc) -> str:
    """': <error.message>' from an OpenAI-style error body, else ''."""
    try:
        body = json.loads(exc.read().decode("utf-8", "replace"))
        msg = (body.get("error") or {}).get("message")
        return f": {str(msg)[:200]}" if msg else ""
    except Exception:  # noqa: BLE001 - the status code alone is enough
        return ""


class JsonStore:
    """A small JSON dict on disk (written atomically)."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.data: dict = {}
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    self.data = json.load(f)
            except (OSError, ValueError):
                self.data = {}

    def get(self, k):
        return self.data.get(k)

    def set(self, k, v) -> None:
        self.data[k] = v
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)


class SolarClient:
    """chat() -> {"status": "ok", "content"} or {"status": "error" | "skipped", "error"}; logs every attempt."""

    def __init__(self, cfg: dict, log_path: str | None, purpose: str, *, post=_post, clock=time.time,
                 timeout: float = TIMEOUT, max_calls: int = MAX_CALLS, budget_seconds: float | None = BUDGET_SECONDS,
                 max_failures: int = MAX_FAILURES) -> None:
        self.cfg, self.log_path, self.purpose = cfg, log_path, purpose
        self.post, self.clock, self.timeout = post, clock, timeout
        self.max_calls, self.max_failures = max_calls, max_failures
        self.deadline = None if budget_seconds is None else clock() + budget_seconds
        self.calls = self.failures_in_row = self.errors = 0

    @property
    def model(self) -> str:
        return self.cfg["model"]

    def stop_reason(self) -> str | None:
        if self.calls >= self.max_calls:
            return f"call limit {self.max_calls} reached"
        if self.deadline is not None and self.clock() >= self.deadline:
            return "time budget used up"
        if self.failures_in_row >= self.max_failures:
            return f"{self.max_failures} failures in a row"
        return None

    def _log(self, entry: dict) -> None:
        if not self.log_path:
            return
        os.makedirs(os.path.dirname(os.path.abspath(self.log_path)), exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(scrub(entry, self.cfg.get("key")), ensure_ascii=False) + "\n")

    def chat(self, ident: str, messages: list[dict], max_tokens: int = 400) -> dict:
        why = self.stop_reason()
        if why:
            return {"status": "skipped", "error": why}
        self.calls += 1
        t0 = self.clock()
        payload = {"model": self.model, "messages": messages, "temperature": 0, "max_tokens": max_tokens}
        entry = {"utc": now_iso(), "purpose": self.purpose, "event": ident, "provider": "solar", "model": self.model,
                 "host": host_of(self.cfg["base"]), "timeout": self.timeout, "messages": messages}
        try:
            body = self.post(f"{self.cfg['base']}/chat/completions", self.cfg["key"], payload, timeout=self.timeout)
            content = scrub(body["choices"][0]["message"].get("content") or "", self.cfg.get("key"))
            self.failures_in_row = 0
            entry.update(status="ok", response=content, response_model=body.get("model"),
                         usage=body.get("usage"), seconds=round(self.clock() - t0, 2))
            self._log(entry)
            return {"status": "ok", "content": content}
        except (urllib.error.URLError, TimeoutError, OSError, KeyError, IndexError, TypeError, ValueError) as exc:
            self.failures_in_row += 1
            self.errors += 1
            err = f"{type(exc).__name__}: {exc}"
            if isinstance(exc, urllib.error.HTTPError):
                err = f"HTTPError {exc.code}" + http_error_message(exc)
            err = scrub(err, self.cfg.get("key"))[:300]
            entry.update(status="error", error=err, seconds=round(self.clock() - t0, 2))
            self._log(entry)
            return {"status": "error", "error": err}


# ---------------------------------------------------------------------------- input
def norm_title(t: str) -> str:
    return " ".join(str(t or "").lower().split())


def representative_articles(arts, n: int = N_TITLES) -> list[dict]:
    """The event's articles in time order (tuples (ts, url, ..., domain at 4, title at 5)): the first
    ``n`` that have a URL and a title not seen before, numbered from 1."""
    out, seen = [], set()
    for a in sorted(arts, key=lambda a: (a[0], a[1] or "")):
        title = a[5] if len(a) > 5 else ""
        nt = norm_title(title)
        if not a[1] or not nt or nt in seen:
            continue
        seen.add(nt)
        out.append({"n": len(out) + 1, "title": " ".join(str(title).split()), "domain": a[4] if len(a) > 4 else None,
                    "url": a[1], "utc": now_iso(a[0])})
        if len(out) >= n:
            break
    return out


def event_ident(keys: list[str], surge_time: float) -> str:
    return f"{keys[0]}|{int(surge_time)}"


def titles_block(sources: list[dict]) -> str:
    return "\n".join(f"[{s['n']}] {s['title']}" for s in sources)


def terms_messages(keys: list[str], sources: list[dict]) -> list[dict]:
    user = "키: " + ", ".join(keys) + "\n영어 기사 제목:\n" + titles_block(sources)
    return [{"role": "system", "content": TERMS_SYSTEM}, {"role": "user", "content": user}]


def summary_messages(keys: list[str], sources: list[dict]) -> list[dict]:
    user = ("키: " + ", ".join(keys) + "\n번호가 붙은 영어 기사 제목:\n" + titles_block(sources)
            + f"\n인용 가능한 번호: 1~{len(sources)}")
    return [{"role": "system", "content": SUMMARY_SYSTEM}, {"role": "user", "content": user}]


# ---------------------------------------------------------------------------- output checks
def extract_json(text: str):
    """The first JSON object in the text (code fences allowed); ValueError if none parses."""
    s = (text or "").strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.I).strip()
    try:
        obj = json.loads(s)
    except ValueError:
        i, j = s.find("{"), s.rfind("}")
        if i < 0 or j <= i:
            raise ValueError("no JSON object in the answer")
        obj = json.loads(s[i:j + 1])
    if not isinstance(obj, dict):
        raise ValueError("answer is not a JSON object")
    return obj


def parse_terms(text: str) -> list[str]:
    """1-3 Korean terms; ValueError when the answer has none."""
    obj = extract_json(text)
    raw = obj.get("terms")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        raise ValueError("'terms' is not a list")
    out = []
    for t in raw:
        if not isinstance(t, str):
            continue
        t = " ".join(t.replace('"', " ").split())
        if t and len(t) <= 40 and HANGUL.search(t) and t not in out:
            out.append(t)
    if not out:
        raise ValueError("no Korean search term in 'terms'")
    return out[:3]


def parse_summary(text: str, n_sources: int) -> dict:
    """{"title", "lines", "cited"}; ValueError on a broken answer or a citation outside 1..n_sources."""
    obj = extract_json(text)
    title, lines = obj.get("title"), obj.get("summary")
    if isinstance(lines, str):
        lines = [x for x in lines.splitlines() if x.strip()]
    if not isinstance(title, str) or not title.strip():
        raise ValueError("missing 'title'")
    if not isinstance(lines, list) or len(lines) != 2 or not all(isinstance(x, str) and x.strip() for x in lines):
        raise ValueError("'summary' is not 2 lines")
    title = " ".join(title.split())
    lines = [" ".join(x.split()) for x in lines]
    cited = sorted({int(c) for c in CITE.findall(title + " " + " ".join(lines))})
    bad = [c for c in cited if not 1 <= c <= n_sources]
    if bad:
        raise ValueError(f"cites missing article numbers {bad} (have 1..{n_sources})")
    if not all(CITE.search(x) for x in lines):
        raise ValueError("a summary line has no citation")
    if "\n" in title or len(title) > 80:
        raise ValueError("title is not one short line")
    return {"title": title, "lines": lines, "cited": cited}


# ---------------------------------------------------------------------------- tasks
class CardLlm:
    """Terms and summaries for one live update. ``terms_client`` / ``summary_client``: SolarClient or None."""

    def __init__(self, cache_dir: str, terms_client: SolarClient | None, summary_client: SolarClient | None) -> None:
        self.terms_cache = JsonStore(os.path.join(cache_dir, "llm_terms.json"))
        self.summary_cache = JsonStore(os.path.join(cache_dir, "llm_summaries.json"))
        self.terms_client, self.summary_client = terms_client, summary_client
        self.stats = {"terms": {"cached": 0, "ok": 0, "invalid": 0, "error": 0, "skipped": 0},
                      "summary": {"cached": 0, "ok": 0, "rejected": 0, "error": 0, "skipped": 0}}

    @classmethod
    def from_env(cls, live_root: str, env=None, **client_kw) -> "CardLlm | None":
        cfg = solar_config(env)
        if cfg is None:
            return None
        d = os.path.join(live_root, "llm")
        log = os.path.join(d, "llm_log.jsonl")
        return cls(d, SolarClient(cfg, log, "korean_terms", **client_kw),
                   SolarClient(cfg, log, "card_summary", **client_kw))

    def public(self) -> dict:
        c = self.terms_client or self.summary_client
        return {"provider": PROVIDER_LABEL, "model": c.model if c else None,
                "terms_calls": self.terms_client.calls if self.terms_client else 0,
                "summary_calls": self.summary_client.calls if self.summary_client else 0, "stats": self.stats}

    def cached_terms(self, keys: list[str], surge_time: float) -> dict | None:
        """The cached term result of the event (no call), or None."""
        return self.terms_cache.get(f"{TERMS_VERSION}|{event_ident(keys, surge_time)}")

    def korean_terms(self, keys: list[str], surge_time: float, sources: list[dict]) -> dict:
        """{"status": "ok", "terms", "model", ...} or {"status": "invalid" | "error" | "skipped" | "no_titles", ...}."""
        ident = event_ident(keys, surge_time)
        ck = f"{TERMS_VERSION}|{ident}"
        got = self.terms_cache.get(ck)
        if got is not None:
            self.stats["terms"]["cached"] += 1
            return dict(got, cached=True)
        if not sources:
            return {"status": "no_titles"}
        if self.terms_client is None:
            return {"status": "skipped", "error": "no LLM"}
        r = self.terms_client.chat(ident, terms_messages(keys, sources), max_tokens=200)
        if r["status"] != "ok":
            self.stats["terms"][r["status"]] += 1
            return {"status": r["status"], "error": r["error"], "cached": False}
        res = {"model": self.terms_client.model, "created_utc": now_iso(), "titles": [s["title"] for s in sources]}
        try:
            res.update(status="ok", terms=parse_terms(r["content"]))
        except ValueError as e:
            res.update(status="invalid", error=str(e)[:200], raw=r["content"][:500])
        self.stats["terms"][res["status"]] += 1
        self.terms_cache.set(ck, res)
        return dict(res, cached=False)

    def card_summary(self, keys: list[str], surge_time: float, sources: list[dict]) -> dict:
        """{"status": "ok", "title", "lines", "cited", "model", ...} or a non-ok status (show the offline summary)."""
        if not sources:
            return {"status": "no_titles"}
        h = hashlib.sha1(titles_block(sources).encode("utf-8")).hexdigest()[:12]
        ck = f"{SUMMARY_VERSION}|{event_ident(keys, surge_time)}|{h}"
        got = self.summary_cache.get(ck)
        if got is not None:
            self.stats["summary"]["cached"] += 1
            return dict(got, cached=True)
        if self.summary_client is None:
            return {"status": "skipped", "error": "no LLM"}
        r = self.summary_client.chat(event_ident(keys, surge_time), summary_messages(keys, sources), max_tokens=400)
        if r["status"] != "ok":
            self.stats["summary"][r["status"]] += 1
            return {"status": r["status"], "error": r["error"], "cached": False}
        res = {"model": self.summary_client.model, "created_utc": now_iso()}
        try:
            res.update(status="ok", **parse_summary(r["content"], len(sources)))
        except ValueError as e:
            res.update(status="rejected", error=str(e)[:200], raw=r["content"][:500])
        self.stats["summary"][res["status"]] += 1
        self.summary_cache.set(ck, res)
        return dict(res, cached=False)
