"""LLM for the live cards: Korean search terms and Korean card summaries (step 14).

Provider selection and generation are shared with the question agents through
trendpulse.llm (LLM / GLM / Claude / Solar). No key means Wikidata terms and offline summaries.
The key is sent in the Authorization header
and is never printed, logged or written to a file (every logged text is also scrubbed of it).

Calls (SolarClient)
  POST {base}/chat/completions, temperature 0, timeout 20 s. One client per purpose per run, each with
  at most max_calls (50) calls and a time budget (budget_seconds); after max_failures (3) transport
  failures in a row the client stops calling for the rest of the run. HTTP 429 and 5xx are retried
  after 2, 4 and 8 s (at most 3 retries, not past the time budget). Every attempt is appended to
  <live>/llm/llm_log.jsonl: time, purpose, event, provider, model, host, prompt messages, response
  text, status, error, seconds, attempt.
  z.ai (host api.z.ai, e.g. glm-4.7-flash): the payload carries "thinking": {"type": "disabled"}, since
  the reasoning model otherwise spends max_tokens on reasoning and returns an empty content.
  An answer whose content is empty is status "empty" (error "empty(추론만)" when only
  reasoning_content came back, "empty" otherwise); it is not cached and is asked again on a later run.
  Gemini (host generativelanguage.googleapis.com, OpenAI-compatible endpoint): the payload carries
  "reasoning_effort": "minimal" (no z.ai "thinking" field) and the timeout is 60 s. If Gemini rejects
  "minimal" with HTTP 400, the same call is sent once more with "low", and the client keeps "low" for
  the rest of the run.
  CardLlm waits 1 s before the calls of each new event (EVENT_PAUSE).

Korean search terms (korean_terms)
  Input: the event's key names + up to 5 representative English titles (representative_articles:
  the event's articles in time order, first 5 with a URL and a title not seen before). Output: JSON
  {"terms": [1-3 Korean search terms]} (max_tokens 800); a term must contain Hangul, at most 40 characters, at most 3
  kept. A valid answer is cached in <live>/llm/llm_terms.json by event identity (first key + surge
  time), so an event is never asked twice. Broken JSON / no valid term is cached as "invalid" too (the
  same input would give the same answer); a transport failure or timeout is not cached (asked again on
  a later run). Without a valid term the recheck uses the Wikidata term (trendpulse/gkg_recheck.py).

Card summary (card_summary)
  Input: the same numbered English titles [1]..[n]. Output: JSON {"title": Korean title (1 line),
  "summary": [2 Korean lines]} (max_tokens 1200), each summary line citing title numbers as [1] or [2][3]. The answer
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

from trendpulse import llm
from trendpulse.agent import _post

TIMEOUT = 20.0
GEMINI_TIMEOUT = 60.0
GEMINI_EFFORTS = ("minimal", "low")     # first choice, then the fallback after an HTTP 400
MAX_CALLS = 50
BUDGET_SECONDS = 150.0
MAX_FAILURES = 3
RETRY_DELAYS = (2.0, 4.0, 8.0)
EVENT_PAUSE = 1.0
TERMS_MAX_TOKENS = 800
SUMMARY_MAX_TOKENS = 1200
N_TITLES = 5
# terms-2 (2026-12-01): event-centred Korean terms, terms with Latin letters dropped. L3h (v3) was scored with it.
# terms-3 (2026-12-01, POST-HOC service change after the L3h scoring): upper-case acronyms of 2-5 letters
#   (BBC, FBI, NASA) are allowed; a one-word term or a term made only of generic words is dropped.
TERMS_VERSION = "terms-3"
SUMMARY_VERSION = "summary-2"    # 2026-12-01: names passed as '관련 이름'; an answer using the word '키' is rewritten once
PROVIDER_LABEL = "Solar"
HANGUL = re.compile(r"[가-힣]")
LATIN = re.compile(r"[A-Za-z]")
LATIN_RUN = re.compile(r"[A-Za-z]+")
ACRONYM = re.compile(r"[A-Z]{2,5}")
# words that say nothing about which event it is; a term made only of these is dropped
GENERIC_WORDS = frozenset("""티케팅 티켓 예매 뉴스 소식 속보 사건 사고 이슈 논란 화제 발표 공개 업데이트 영상 사진 인터뷰
기자회견 회견 회의 보도 결과 경기 하이라이트 공연 콘서트 방송 출연 근황 반응 정보 정리 현황 상황 최신 오늘 어제 이번 관련""".split())
CITE = re.compile(r"\[(\d+)\]")
# the word 키 alone or with a particle (not 키이우, 터키, 키르기스스탄 ...)
KEY_WORD = re.compile(r"(?<![가-힣])키(?:은|는|이|가|을|를|의|와|과|로|도|만|에)?(?![가-힣])")

TERMS_SYSTEM = """너는 해외 사건이 한국 언론에 보도됐는지 찾기 위한 한국어 뉴스 검색어를 만든다.
입력: 사건과 관련된 이름(인물 P:, 기관 O:, 장소 L:)과 그 사건의 영어 기사 제목들.
규칙:
1. 인물 이름 중심이 아니라 사건 자체를, 한국 언론이 기사 제목에 쓸 법한 한국어로 쓴다. 검색어 1~3개.
2. 각 검색어는 2~5 단어. 외국 인명·지명은 한국 언론의 한글 표기로 쓰고, 사건 종류(예: 총기난사, 산불, 운항 중단, 파업)를 넣는다.
   예: "미국 전역 항공 운항 중단", "폴란드 크라쿠프 총기난사"
3. 영어 단어는 쓰지 않는다. 다만 한국 언론도 그대로 쓰는 대문자 약어(예: BBC, FBI, NASA)는 써도 된다.
   한 단어짜리 검색어나 '티케팅', '소식'처럼 어느 사건인지 알 수 없는 일반어만으로 된 검색어는 쓰지 않는다.
   제목에 없는 사실은 넣지 않는다. 가장 구체적인 검색어를 먼저 쓴다.
4. 출력은 JSON 하나만: {"terms": ["검색어1", "검색어2"]}"""

SUMMARY_SYSTEM = """너는 해외 뉴스 카드를 한국어로 요약한다. 근거는 번호가 붙은 영어 기사 제목뿐이다.
규칙:
1. 한국어 제목 1줄(40자 이내)과 요약 2줄을 쓴다.
2. 요약 각 줄 끝에 근거로 쓴 제목 번호를 [1] 또는 [2][3]처럼 붙인다. 주어진 번호만 쓴다.
3. 제목에 없는 사실(숫자, 원인, 결과)은 지어내지 않는다.
4. 입력의 '관련 이름'은 참고용이다. 그 목록이나 입력 형식을 출력에서 언급하지 않는다.
5. 출력은 JSON 하나만: {"title": "한국어 제목", "summary": ["첫 줄 [1]", "둘째 줄 [2]"]}"""
SUMMARY_REWRITE = ("입력 형식이나 이름 목록을 가리키는 말을 빼고, 사건 내용만 같은 JSON 형식으로 다시 써라.")


def now_iso(t: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if t is None else t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def llm_config(env=None) -> dict | None:
    """The shared private provider configuration, or None when offline."""
    from trendpulse.gkg_agent import provider
    p = provider(env)
    if p["name"] == "offline":
        return None
    return dict(p)


solar_config = llm_config  # old name (step 14)


def leftover_llm_vars(env=None) -> list[str]:
    """Names (never values) of LLM_* variables set (provider() uses them only when all three are set)."""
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


def is_zai(base: str | None) -> bool:
    host = urllib.parse.urlsplit(base or "").hostname or ""
    return host == "api.z.ai" or host.endswith(".api.z.ai")


def is_gemini(base: str | None) -> bool:
    return (urllib.parse.urlsplit(base or "").hostname or "") == "generativelanguage.googleapis.com"


def retryable(exc) -> bool:
    """HTTP 429 or 5xx."""
    status = exc.code if isinstance(exc, urllib.error.HTTPError) else getattr(exc, "status", None)
    return isinstance(status, int) and (status == 429 or 500 <= status <= 599)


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
                 sleep=time.sleep, timeout: float | None = None, max_calls: int = MAX_CALLS,
                 budget_seconds: float | None = BUDGET_SECONDS, max_failures: int = MAX_FAILURES,
                 retry_delays=RETRY_DELAYS) -> None:
        self.cfg, self.log_path, self.purpose = dict(cfg), log_path, purpose
        self.cfg["extra"] = dict(cfg.get("extra") or {})
        self.gemini = is_gemini(cfg.get("base"))
        if timeout is None:
            timeout = GEMINI_TIMEOUT if self.gemini else TIMEOUT
        self.effort = GEMINI_EFFORTS[0] if self.gemini else None
        self.post, self.clock, self.sleep, self.timeout = post, clock, sleep, timeout
        self.retry_delays = tuple(retry_delays)
        self.max_calls, self.max_failures = max_calls, max_failures
        self.deadline = None if budget_seconds is None else clock() + budget_seconds
        self.calls = self.failures_in_row = self.errors = 0

    @property
    def model(self) -> str:
        return self.cfg["model"]

    @property
    def label(self) -> str:
        return self.cfg.get("label") or PROVIDER_LABEL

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

    def payload(self, messages: list[dict], max_tokens: int) -> dict:
        p = {"model": self.model, "messages": messages, "temperature": 0,
             **self.cfg["extra"], "max_tokens": max_tokens}
        if is_zai(self.cfg.get("base")):
            p["thinking"] = {"type": "disabled"}
        if self.effort:
            p["reasoning_effort"] = self.effort
        return p

    def _generate(self, messages: list[dict], payload: dict, timeout: float) -> tuple[dict, dict]:
        """Use the common chat adapter; keep raw OpenAI metadata for the existing audit log."""
        prov = {**self.cfg, "timeout": timeout,
                "extra": {k: v for k, v in payload.items()
                          if k not in ("model", "messages", "temperature", "max_tokens")}}
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        turns = [m for m in messages if m["role"] != "system"]
        raw = {}

        def post(url, key, body, timeout=timeout):
            response = self.post(url, key, body, timeout=timeout)
            raw.update(response)
            return response

        client = None
        max_tokens = payload["max_tokens"]
        if prov.get("api") == "anthropic":
            # The outer loop owns retry counts and the deadline. SDK retries would
            # otherwise multiply the number of attempts and exceed that budget.
            try:
                client = llm._claude_client(prov).with_options(max_retries=0, timeout=timeout)
            except ImportError as exc:
                raise llm.LLMError("Claude를 쓰려면 anthropic 패키지가 필요합니다.") from exc
            # Claude's output allowance includes thinking as well as the short JSON.
            max_tokens = max(max_tokens, 4000)
        reply = llm.chat(prov, system, turns, json_mode=True, temperature=0,
                         effort="low", max_tokens=max_tokens, post=post, client=client)
        return reply, raw

    def chat(self, ident: str, messages: list[dict], max_tokens: int = 400) -> dict:
        """One call; HTTP 429 / 5xx retried after 2, 4, 8 s; Gemini HTTP 400 on "minimal" -> once more with
        "low". Status ok / empty / error / skipped."""
        why = self.stop_reason()
        if why:
            return {"status": "skipped", "error": why}
        self.calls += 1
        payload = self.payload(messages, max_tokens)
        key = self.cfg.get("key")
        attempt = waits = 0
        while True:
            remaining = None if self.deadline is None else self.deadline - self.clock()
            if remaining is not None and remaining <= 0:
                return {"status": "skipped", "error": "time budget used up"}
            timeout = self.timeout if remaining is None else min(self.timeout, remaining)
            attempt += 1
            t0 = self.clock()
            entry = {"utc": now_iso(), "purpose": self.purpose, "event": ident,
                     "provider": self.cfg.get("name") or "solar", "model": self.model,
                     "host": host_of(self.cfg["base"]), "timeout": timeout, "attempt": attempt,
                     "thinking": payload.get("thinking"), "reasoning_effort": payload.get("reasoning_effort"),
                     "max_tokens": max_tokens,
                     "messages": [{k: v for k, v in m.items() if k != "native"} for m in messages]}
            try:
                reply, body = self._generate(messages, payload, timeout)
                choice = (body.get("choices") or [{}])[0]
                msg = choice.get("message") or {}
                content = scrub(reply["text"], key)
                reasoning = msg.get("reasoning_content") or ""
                self.failures_in_row = 0
                entry.update(response=content, response_model=body.get("model") or self.model,
                             usage=body.get("usage") or reply.get("usage"),
                             finish_reason=choice.get("finish_reason"),
                             seconds=round(self.clock() - t0, 2))
                if content.strip():
                    entry.update(status="ok")
                    self._log(entry)
                    return {"status": "ok", "content": content, "assistant": reply["assistant"]}
                err = "empty(추론만)" if str(reasoning).strip() else "empty"
                entry.update(status="empty", error=err, reasoning_chars=len(str(reasoning)))
                self._log(entry)
                return {"status": "empty", "error": err}
            except (llm.LLMError, urllib.error.URLError, TimeoutError, OSError, KeyError, IndexError,
                    TypeError, ValueError) as exc:
                err = f"{type(exc).__name__}: {exc}"
                if isinstance(exc, urllib.error.HTTPError):
                    err = f"HTTPError {exc.code}" + http_error_message(exc)
                    try:
                        exc.close()
                    except Exception:  # noqa: BLE001 - only frees the connection
                        pass
                err = scrub(err, key)[:300]
                entry.update(status="error", error=err, seconds=round(self.clock() - t0, 2))
                if (isinstance(exc, urllib.error.HTTPError) and exc.code == 400
                        and payload.get("reasoning_effort") == GEMINI_EFFORTS[0]):
                    self.effort = GEMINI_EFFORTS[1]
                    payload = self.payload(messages, max_tokens)
                    entry.update(retry_with={"reasoning_effort": self.effort})
                    self._log(entry)
                    continue
                delay = self.retry_delays[waits] if waits < len(self.retry_delays) else None
                if (delay is not None and retryable(exc)
                        and (self.deadline is None or self.clock() + delay < self.deadline)):
                    entry.update(retry_in=delay)
                    self._log(entry)
                    waits += 1
                    self.sleep(delay)
                    continue
                self._log(entry)
                self.failures_in_row += 1
                self.errors += 1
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
    user = "관련 이름: " + ", ".join(keys) + "\n영어 기사 제목:\n" + titles_block(sources)
    return [{"role": "system", "content": TERMS_SYSTEM}, {"role": "user", "content": user}]


def summary_messages(keys: list[str], sources: list[dict]) -> list[dict]:
    user = ("관련 이름: " + ", ".join(keys) + "\n번호가 붙은 영어 기사 제목:\n" + titles_block(sources)
            + f"\n인용 가능한 번호: 1~{len(sources)}")
    return [{"role": "system", "content": SUMMARY_SYSTEM}, {"role": "user", "content": user}]


# ---------------------------------------------------------------------------- output checks
THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)


def first_json_object(s: str):
    """The first position in ``s`` where a JSON object parses, or None."""
    dec = json.JSONDecoder()
    i = s.find("{")
    while i >= 0:
        try:
            obj, _ = dec.raw_decode(s, i)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
        i = s.find("{", i + 1)
    return None


def extract_json(text: str):
    """The first JSON object in the answer; <think> blocks, ```json fences and text around it are ignored.
    ValueError if none parses."""
    s = THINK.sub(" ", text or "")
    if re.search(r"</think>", s, re.I):          # an opening tag cut off: keep what follows the last close
        s = re.split(r"</think>", s, flags=re.I)[-1]
    for block in FENCE.findall(s):
        obj = first_json_object(block)
        if obj is not None:
            return obj
    obj = first_json_object(s)
    if obj is None:
        raise ValueError("no JSON object in the answer")
    return obj


def term_ok(t: str) -> bool:
    """terms-3: Hangul, at most 40 characters, at least 2 words, Latin letters only as upper-case acronyms of
    2-5 letters, and not made only of GENERIC_WORDS."""
    words = t.split()
    return (bool(t) and len(t) <= 40 and bool(HANGUL.search(t)) and len(words) >= 2
            and all(ACRONYM.fullmatch(x) for x in LATIN_RUN.findall(t))
            and not all(w in GENERIC_WORDS for w in words))


def parse_terms(text: str) -> list[str]:
    """1-3 Korean terms that pass term_ok (terms-3). ValueError when the answer has none."""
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
        if term_ok(t) and t not in out:
            out.append(t)
    if not out:
        raise ValueError("no usable Korean search term in 'terms' (terms-3 rules)")
    return out[:3]


class KeyWordError(ValueError):
    """The summary uses the word '키' (the input format leaked into the card)."""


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
    if KEY_WORD.search(title + " " + " ".join(lines)):
        raise KeyWordError("uses the word '키'")
    return {"title": title, "lines": lines, "cited": cited}


# ---------------------------------------------------------------------------- tasks
class CardLlm:
    """Terms and summaries for one live update. ``terms_client`` / ``summary_client``: SolarClient or None."""

    def __init__(self, cache_dir: str, terms_client: SolarClient | None, summary_client: SolarClient | None,
                 *, sleep=time.sleep, pause: float = EVENT_PAUSE) -> None:
        self.sleep, self.pause, self.last_event = sleep, pause, None
        self.terms_cache = JsonStore(os.path.join(cache_dir, "llm_terms.json"))
        self.summary_cache = JsonStore(os.path.join(cache_dir, "llm_summaries.json"))
        self.terms_client, self.summary_client = terms_client, summary_client
        self.stats = {"terms": {"cached": 0, "ok": 0, "invalid": 0, "empty": 0, "error": 0, "skipped": 0},
                      "summary": {"cached": 0, "ok": 0, "rejected": 0, "empty": 0, "error": 0, "skipped": 0}}

    def pace(self, ident: str) -> None:
        """Wait ``pause`` seconds before the first call of an event other than the last one called."""
        if self.last_event is not None and ident != self.last_event and self.pause > 0:
            self.sleep(self.pause)
        self.last_event = ident

    @classmethod
    def from_env(cls, live_root: str, env=None, **client_kw) -> "CardLlm | None":
        cfg = llm_config(env)
        if cfg is None:
            return None
        d = os.path.join(live_root, "llm")
        log = os.path.join(d, "llm_log.jsonl")
        return cls(d, SolarClient(cfg, log, "korean_terms", **client_kw),
                   SolarClient(cfg, log, "card_summary", **client_kw))

    def public(self) -> dict:
        c = self.terms_client or self.summary_client
        return {"provider": c.label if c else PROVIDER_LABEL, "model": c.model if c else None,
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
        self.pace(ident)
        r = self.terms_client.chat(ident, terms_messages(keys, sources), max_tokens=TERMS_MAX_TOKENS)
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

    @property
    def label(self) -> str:
        c = self.summary_client or self.terms_client
        return c.label if c else PROVIDER_LABEL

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
        self.pace(event_ident(keys, surge_time))
        r = self.summary_client.chat(event_ident(keys, surge_time), summary_messages(keys, sources),
                                     max_tokens=SUMMARY_MAX_TOKENS)
        if r["status"] != "ok":
            self.stats["summary"][r["status"]] += 1
            return {"status": r["status"], "error": r["error"], "cached": False}
        res = {"model": self.summary_client.model, "created_utc": now_iso()}
        try:
            res.update(status="ok", **parse_summary(r["content"], len(sources)))
        except KeyWordError as e:       # one rewrite; still '키' (or any failure) -> rejected, offline summary
            res.update(status="rejected", error=str(e)[:200], raw=r["content"][:500])
            msgs = summary_messages(keys, sources) + [r.get("assistant", {"role": "assistant", "content": r["content"]}),
                                                      {"role": "user", "content": SUMMARY_REWRITE}]
            r2 = self.summary_client.chat(event_ident(keys, surge_time), msgs, max_tokens=SUMMARY_MAX_TOKENS)
            res["rewritten"] = True
            if r2["status"] == "ok":
                try:
                    res = {"model": res["model"], "created_utc": res["created_utc"], "rewritten": True,
                           "status": "ok", **parse_summary(r2["content"], len(sources))}
                except ValueError as e2:
                    res.update(error=f"after rewrite: {e2}"[:200], raw=r2["content"][:500])
            else:
                res.update(error=f"rewrite call {r2['status']}: {r2.get('error')}"[:200])
        except ValueError as e:
            res.update(status="rejected", error=str(e)[:200], raw=r["content"][:500])
        self.stats["summary"][res["status"]] += 1
        self.summary_cache.set(ck, res)
        return dict(res, cached=False)
