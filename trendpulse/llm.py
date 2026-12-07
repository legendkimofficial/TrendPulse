"""Which chat model the app talks to, and one call shape for all of them (``chat``).

Keys are read from the environment only. The first provider whose key is set wins:

  1. LLM_API_KEY + LLM_BASE_URL + LLM_MODEL    any OpenAI-compatible API (all three needed)
  2. ZAI_API_KEY (+ ZAI_BASE_URL, ZAI_MODEL)    Z.ai GLM
  3. ANTHROPIC_API_KEY (+ ANTHROPIC_MODEL, ANTHROPIC_EFFORT, ANTHROPIC_BASE_URL)   Claude
  4. UPSTAGE_API_KEY (+ UPSTAGE_BASE_URL, UPSTAGE_MODEL)   Upstage Solar

``LLM_PROVIDER=llm|zai|claude|solar`` picks one explicitly (its key must still be set).
1, 2 and 4 speak the OpenAI-compatible ``POST {base}/chat/completions`` (plain urllib);
Claude goes through the official ``anthropic`` SDK (Messages API). Callers use ``chat()``
with provider-neutral turns and never see either wire format.

Claude notes (Claude API skill reference, read 2026-12-02; anthropic SDK 2.16):
  * default model claude-opus-5-5. Thinking is always on there and cannot be disabled;
    depth is set with ``output_config.effort`` (we send "low" for JSON extraction,
    "medium" for the agent; ANTHROPIC_EFFORT overrides both).
  * a forced ``tool_choice`` (any / tool) returns 400 on Opus 5.5 and Sonnet 5.5, so the
    agent runs its first tools itself, as for GLM, and passes the results as data in the
    question (not as a made-up assistant tool turn).
  * ``temperature`` is not accepted (400) -> never sent.
  * assistant turns go back exactly as received (``response.content``), thinking blocks
    included; the conversation is append-only.
  * opus-5-5 / sonnet-5-5 requests opt into server-side refusal fallbacks
    (beta ``server-side-fallback-2026-07-01``, ``fallbacks="default"``): if the model
    declines, the API reruns the request on a fallback model inside the same call.
    ``stop_reason == "refusal"`` after that means the whole chain declined.

Z.ai notes (docs.z.ai, read 2026-11-25):
  * endpoint https://api.z.ai/api/paas/v4/chat/completions, header ``Authorization: Bearer <key>``.
    Coding Plan keys use https://api.z.ai/api/coding/paas/v4 instead -> set ZAI_BASE_URL.
  * ``tool_choice`` accepts only "auto". The agent therefore runs its first tools itself
    for GLM instead of forcing a call with "required" (see ``forced_tools``).
  * ``tool_calls[].function.arguments`` is documented as a JSON string in requests but an
    object in responses -> ``tool_args`` accepts both.
  * ``response_format={"type": "json_object"}`` is supported for text models.
  * glm-5.3 always reasons and ``reasoning_effort`` defaults to "max"; we send "low"
    (override with ZAI_REASONING_EFFORT) because keyword work does not need long reasoning.
  * Default model glm-4.7-flash is listed as free on the pricing page but is not in the
    API schema's model enum [unverified]; run ``python scripts/check_llm.py`` once.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping

ZAI_BASE_URL = "https://api.z.ai/api/paas/v4"
ZAI_MODEL = "glm-4.7-flash"
SOLAR_BASE_URL = "https://api.upstage.ai/v1"
SOLAR_MODEL = "solar-pro2"
CLAUDE_BASE_URL = "https://api.anthropic.com"
CLAUDE_MODEL = "claude-opus-5-5"
CLAUDE_MAX_TOKENS = 16000             # non-streaming; adaptive thinking counts toward it
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-1", "claude-fable-5-2"}


class LLMError(RuntimeError):
    """A model call failed. ``status`` is the HTTP status when there was one."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def provider(env: Mapping[str, str] | None = None) -> dict[str, Any] | None:
    """The configured provider, or None (offline). Never logs or returns the key elsewhere."""
    env = os.environ if env is None else env
    get = lambda name: (env.get(name) or "").strip()          # noqa: E731
    choices: dict[str, dict[str, Any]] = {}

    if get("LLM_API_KEY") and get("LLM_BASE_URL") and get("LLM_MODEL"):
        choices["llm"] = {
            "name": "llm", "label": get("LLM_LABEL") or "LLM", "api": "openai",
            "base": get("LLM_BASE_URL").rstrip("/"), "model": get("LLM_MODEL"), "key": get("LLM_API_KEY"),
            # Unknown API: assume the OpenAI behaviour unless told otherwise.
            "forced_tools": get("LLM_TOOL_CHOICE_REQUIRED") != "0",
            "json_mode": get("LLM_JSON_MODE") == "1",
            "extra": {}, "timeout": 60.0}
    if get("ZAI_API_KEY"):
        model = get("ZAI_MODEL") or ZAI_MODEL
        extra: dict[str, Any] = {}
        if model.startswith("glm-5.3"):
            extra["reasoning_effort"] = get("ZAI_REASONING_EFFORT") or "low"
        choices["zai"] = {
            "name": "glm", "label": "GLM", "api": "openai",
            "base": (get("ZAI_BASE_URL") or ZAI_BASE_URL).rstrip("/"), "model": model, "key": get("ZAI_API_KEY"),
            "forced_tools": False, "json_mode": True, "extra": extra,
            "timeout": 90.0}                                 # reasoning models answer slowly
    if get("ANTHROPIC_API_KEY"):
        choices["claude"] = {
            "name": "claude", "label": "Claude", "api": "anthropic",
            "base": (get("ANTHROPIC_BASE_URL") or CLAUDE_BASE_URL).rstrip("/"),
            "model": get("ANTHROPIC_MODEL") or CLAUDE_MODEL, "key": get("ANTHROPIC_API_KEY"),
            "forced_tools": False, "seed_as_text": True, "json_mode": True,
            "effort": get("ANTHROPIC_EFFORT") or None, "extra": {}, "timeout": 120.0}
    if get("UPSTAGE_API_KEY"):
        choices["solar"] = {
            "name": "solar", "label": "Solar", "api": "openai",
            "base": (get("UPSTAGE_BASE_URL") or SOLAR_BASE_URL).rstrip("/"),
            "model": get("UPSTAGE_MODEL") or SOLAR_MODEL, "key": get("UPSTAGE_API_KEY"),
            "forced_tools": True, "json_mode": False, "extra": {}, "timeout": 60.0}

    wanted = get("LLM_PROVIDER").lower()
    if wanted:
        return choices.get(wanted)
    for name in ("llm", "zai", "claude", "solar"):
        if name in choices:
            return choices[name]
    return None


def public(prov: dict[str, Any] | None) -> dict[str, Any]:
    """What the browser may see: no key, only the host of the base URL."""
    if not prov:
        return {"enabled": False, "name": None, "label": None, "model": None, "host": None}
    return {"enabled": True, "name": prov["name"], "label": prov["label"], "model": prov["model"],
            "host": urllib.parse.urlsplit(prov["base"]).hostname}


def payload(prov: dict[str, Any], messages: list[dict], *, tools: list[dict] | None = None,
            tool_choice: str = "auto", json_mode: bool = False, temperature: float = 0.2) -> dict[str, Any]:
    body: dict[str, Any] = {"model": prov["model"], "messages": messages, "temperature": temperature,
                            **prov.get("extra", {})}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = tool_choice if prov.get("forced_tools") else "auto"
    if json_mode and prov.get("json_mode"):
        body["response_format"] = {"type": "json_object"}
    return body


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None        # a 3xx becomes an HTTPError: never re-send the key to another host


_OPENER = urllib.request.build_opener(_NoRedirect)


def post(url: str, key: str, body: dict, timeout: float = 60) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with _OPENER.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


http_post = post                  # ``chat`` has a parameter named ``post``


# ---------------------------------------------------------------------- one call, any provider
def chat(prov: dict[str, Any], system: str, turns: list[dict], *, tools: list[dict] | None = None,
         force_tool: bool = False, json_mode: bool = False, temperature: float = 0.2,
         effort: str | None = None, max_tokens: int | None = None,
         post: Callable | None = None, client: Any = None) -> dict[str, Any]:
    """One model call. ``turns`` are provider-neutral:

        {"role": "user", "content": str}
        {"role": "assistant", "content": str, "tool_calls": [{"id", "name", "args"}]}   (tool_calls optional)
        a previous reply's ``assistant`` value, appended unchanged
        {"role": "tool", "id": <tool call id>, "content": str}

    ``tools`` are OpenAI-style function definitions (converted for Claude).
    ``force_tool`` asks for a tool call where the API allows it (ignored otherwise).
    ``post`` / ``client`` replace the network for tests.
    Returns {"text", "tool_calls": [{"id", "name", "args"}], "assistant": turn to append, "usage"}.
    """
    if prov.get("api") == "anthropic":
        return _chat_claude(prov, system, turns, tools=tools, json_mode=json_mode,
                            effort=effort, max_tokens=max_tokens, client=client)
    return _chat_openai(prov, system, turns, tools=tools, force_tool=force_tool, json_mode=json_mode,
                        temperature=temperature, max_tokens=max_tokens, post=post or http_post)


def _openai_messages(system: str, turns: list[dict]) -> list[dict]:
    out: list[dict] = [{"role": "system", "content": system}] if system else []
    for t in turns:
        if t["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": t["id"], "content": t["content"]})
        elif t["role"] == "assistant" and "native" in t:
            out.append(t["native"])
        elif t["role"] == "assistant" and t.get("tool_calls"):
            out.append({"role": "assistant", "content": t.get("content") or "", "tool_calls": [
                {"id": c["id"], "type": "function",
                 "function": {"name": c["name"], "arguments": json.dumps(c["args"], ensure_ascii=False)}}
                for c in t["tool_calls"]]})
        else:
            out.append({"role": t["role"], "content": t.get("content") or ""})
    return out


def _chat_openai(prov, system, turns, *, tools, force_tool, json_mode, temperature, max_tokens, post) -> dict:
    body = payload(prov, _openai_messages(system, turns), tools=tools,
                   tool_choice="required" if force_tool else "auto", json_mode=json_mode, temperature=temperature)
    if max_tokens:
        body["max_tokens"] = max_tokens
    res = post(f"{prov['base']}/chat/completions", prov["key"], body, timeout=prov.get("timeout", 60))
    msg = res["choices"][0]["message"]
    text = msg.get("content") or ""
    calls, sent = [], []
    for call in msg.get("tool_calls") or []:
        args = tool_args(call)
        # Echo arguments back as a JSON string, the form every OpenAI-compatible API accepts.
        sent.append({**call, "function": {**call["function"], "arguments": json.dumps(args, ensure_ascii=False)}})
        calls.append({"id": call["id"], "name": call["function"]["name"], "args": args})
    turn: dict[str, Any] = {"role": "assistant", "content": text}
    if calls:
        turn.update(tool_calls=calls, native={"role": "assistant", "content": text, "tool_calls": sent})
    usage = res.get("usage") or {}
    return {"text": text, "tool_calls": calls, "assistant": turn,
            "usage": {"input": usage.get("prompt_tokens"), "output": usage.get("completion_tokens")}}


_CLIENTS: dict[tuple, Any] = {}


def _claude_client(prov: dict[str, Any]):
    """One SDK client per (key, base URL, timeout), reused across calls (keeps its connection pool)."""
    import anthropic
    k = (prov["key"], prov["base"], prov.get("timeout", 120.0))
    if k not in _CLIENTS:
        _CLIENTS[k] = anthropic.Anthropic(api_key=prov["key"], base_url=prov["base"], timeout=k[2],
                                          max_retries=2)   # the SDK retries 408/409/429/5xx and connection errors
    return _CLIENTS[k]


def _claude_messages(turns: list[dict]) -> list[dict]:
    out: list[dict] = []
    for t in turns:
        if t["role"] == "tool":
            block = {"type": "tool_result", "tool_use_id": t["id"], "content": t["content"]}
            last = out[-1] if out else None
            # every result of one assistant turn goes back in a single user message
            if last and last["role"] == "user" and isinstance(last["content"], list) \
                    and all(isinstance(b, dict) and b.get("type") == "tool_result" for b in last["content"]):
                last["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        elif t["role"] == "assistant" and "native" in t:
            out.append({"role": "assistant", "content": t["native"]})       # as received, thinking included
        elif t["role"] == "assistant" and t.get("tool_calls"):
            blocks = [{"type": "text", "text": t["content"]}] if t.get("content") else []
            blocks += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]}
                       for c in t["tool_calls"]]
            out.append({"role": "assistant", "content": blocks})
        else:
            out.append({"role": t["role"], "content": t.get("content") or ""})
    return out


def _chat_claude(prov, system, turns, *, tools, json_mode, effort, max_tokens, client) -> dict:
    try:
        import anthropic
    except ImportError as exc:
        raise LLMError("Claude를 쓰려면 anthropic 패키지가 필요합니다: pip install -r requirements.txt") from exc
    if json_mode:
        system = (system + "\n\n" if system else "") + "Reply with one JSON object and nothing else."
    kwargs: dict[str, Any] = {
        "model": prov["model"], "max_tokens": max_tokens or CLAUDE_MAX_TOKENS,
        "messages": _claude_messages(turns),
        "output_config": {"effort": prov.get("effort") or effort or "medium"}}
    if system:
        kwargs["system"] = system
    if tools:
        kwargs["tools"] = [{"name": f["function"]["name"], "description": f["function"].get("description", ""),
                            "input_schema": f["function"].get("parameters") or {"type": "object", "properties": {}}}
                           for f in tools]
    cl = client or _claude_client(prov)
    try:
        if prov["model"] in FALLBACK_MODELS:
            resp = cl.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
        else:
            resp = cl.messages.create(**kwargs)
    except anthropic.RateLimitError as exc:              # 429, already retried by the SDK
        raise LLMError(f"HTTP 429 요청 한도 초과: {exc.message}", 429) from exc
    except anthropic.APIStatusError as exc:              # 400 / 401 / 403 / 404 / 5xx: keep the status for hints
        raise LLMError(f"HTTP {exc.status_code}: {exc.message}", exc.status_code) from exc
    except anthropic.APITimeoutError as exc:
        raise LLMError("응답 시간 초과", None) from exc
    except anthropic.APIConnectionError as exc:
        raise LLMError(f"연결 오류: {exc}", None) from exc
    if resp.stop_reason == "refusal":
        details = getattr(resp, "stop_details", None)
        raise LLMError(f"Claude가 요청을 거절했습니다 (분류: {getattr(details, 'category', None) or '없음'})")
    if resp.stop_reason == "max_tokens":                 # a cut-off reply or tool call is not safe to use
        raise LLMError("응답이 max_tokens에서 잘렸습니다")
    text = "".join(b.text for b in resp.content if b.type == "text")
    calls = [{"id": b.id, "name": b.name, "args": b.input if isinstance(b.input, dict) else {}}
             for b in resp.content if b.type == "tool_use"]
    usage = getattr(resp, "usage", None)
    return {"text": text, "tool_calls": calls,
            "assistant": {"role": "assistant", "content": text, "tool_calls": calls, "native": list(resp.content)},
            "usage": {"input": getattr(usage, "input_tokens", None), "output": getattr(usage, "output_tokens", None)}}


def tool_args(call: dict) -> dict:
    """Arguments of one tool call, whether the API sent a JSON string or an object."""
    raw = (call.get("function") or {}).get("arguments")
    if isinstance(raw, dict):
        return raw
    try:
        val = json.loads(raw or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return val if isinstance(val, dict) else {}


def parse_json_object(text: str) -> dict:
    """The first JSON object in a model reply (tolerates ```json fences and prose around it)."""
    text = (text or "").strip()
    try:
        val = json.loads(text)
        if isinstance(val, dict):
            return val
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the reply")
    val = json.loads(text[start:end + 1])
    if not isinstance(val, dict):
        raise ValueError("reply JSON is not an object")
    return val
