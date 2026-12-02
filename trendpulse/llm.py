"""Which chat model the app talks to, and how a request to it is built.

All providers speak the OpenAI-compatible ``POST {base}/chat/completions`` API.
Keys are read from the environment only. The first provider whose key is set wins:

  1. LLM_API_KEY + LLM_BASE_URL + LLM_MODEL    any OpenAI-compatible API (all three needed)
  2. ZAI_API_KEY (+ ZAI_BASE_URL, ZAI_MODEL)    Z.ai GLM
  3. UPSTAGE_API_KEY (+ UPSTAGE_BASE_URL, UPSTAGE_MODEL)   Upstage Solar

``LLM_PROVIDER=zai|solar|llm`` picks one explicitly (its key must still be set).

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
from typing import Any, Mapping

ZAI_BASE_URL = "https://api.z.ai/api/paas/v4"
ZAI_MODEL = "glm-4.7-flash"
SOLAR_BASE_URL = "https://api.upstage.ai/v1"
SOLAR_MODEL = "solar-pro2"


def provider(env: Mapping[str, str] | None = None) -> dict[str, Any] | None:
    """The configured provider, or None (offline). Never logs or returns the key elsewhere."""
    env = os.environ if env is None else env
    get = lambda name: (env.get(name) or "").strip()          # noqa: E731
    choices: dict[str, dict[str, Any]] = {}

    if get("LLM_API_KEY") and get("LLM_BASE_URL") and get("LLM_MODEL"):
        choices["llm"] = {
            "name": "llm", "label": get("LLM_LABEL") or "LLM",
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
            "name": "glm", "label": "GLM",
            "base": (get("ZAI_BASE_URL") or ZAI_BASE_URL).rstrip("/"), "model": model, "key": get("ZAI_API_KEY"),
            "forced_tools": False, "json_mode": True, "extra": extra,
            "timeout": 90.0}                                 # reasoning models answer slowly
    if get("UPSTAGE_API_KEY"):
        choices["solar"] = {
            "name": "solar", "label": "Solar",
            "base": (get("UPSTAGE_BASE_URL") or SOLAR_BASE_URL).rstrip("/"),
            "model": get("UPSTAGE_MODEL") or SOLAR_MODEL, "key": get("UPSTAGE_API_KEY"),
            "forced_tools": True, "json_mode": False, "extra": {}, "timeout": 60.0}

    wanted = get("LLM_PROVIDER").lower()
    if wanted:
        return choices.get(wanted)
    for name in ("llm", "zai", "solar"):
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


def post(url: str, key: str, body: dict, timeout: float = 60) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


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
