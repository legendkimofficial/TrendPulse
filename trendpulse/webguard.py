"""Request checks shared by the dashboard and the feature modules.

The dashboard binds to 127.0.0.1, which keeps other machines out but not other web pages
open in the same browser:

* DNS rebinding: a page on evil.example can make its own name resolve to 127.0.0.1 and then
  talk to the dashboard as same-origin. Requests whose Host header is not a local name are
  refused (403). ``TRENDPULSE_ALLOWED_HOSTS=192.168.0.5,mybox.local`` adds names when the
  app is deliberately served on a LAN (do that only on a trusted network).
* Cross-site POST: a page can send a "simple" POST (text/plain, form) without a CORS
  preflight, but not an application/json one. State-changing requests must be JSON (415).
* Bodies over 64 KB are refused (413).

Errors under /api come back as JSON ({"error": ...}) so the front-end can show them.
"""
from __future__ import annotations

import math
import os
from typing import Any

from flask import Blueprint, Flask, jsonify, request
from werkzeug.exceptions import HTTPException

LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
MAX_BODY = 64 * 1024
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH"})


class ApiError(ValueError):
    """A request the API refuses; becomes {"error": message} with ``status``."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def allowed_hosts() -> set[str]:
    extra = os.environ.get("TRENDPULSE_ALLOWED_HOSTS", "")
    return set(LOCAL_HOSTS) | {h.strip().lower() for h in extra.split(",") if h.strip()}


def _hostname(host: str) -> str:
    host = (host or "").strip().lower()
    if host.startswith("["):                       # [::1]:5000
        return host[1:host.find("]")] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def check_request():
    """``before_request`` hook. Returns an error response, or None to continue."""
    if _hostname(request.host) not in allowed_hosts():
        return jsonify({"error": "허용되지 않은 Host입니다. 대시보드는 localhost로 여세요."}), 403
    if request.content_length is not None and request.content_length > MAX_BODY:
        return jsonify({"error": f"요청 본문은 {MAX_BODY // 1024} KB까지입니다."}), 413
    if request.method in _WRITE_METHODS and not request.is_json:
        return jsonify({"error": "Content-Type: application/json 요청만 받습니다."}), 415
    return None


def _api_error(exc: ApiError):
    return jsonify({"error": str(exc)}), exc.status


def _http_error(exc: HTTPException):
    if request.path.startswith("/api/"):
        return jsonify({"error": exc.description or exc.name}), exc.code
    return exc


def _server_error(exc: Exception):
    if isinstance(exc, HTTPException):
        return _http_error(exc)
    if request.path.startswith("/api/"):
        return jsonify({"error": f"서버 오류: {type(exc).__name__}"}), 500
    raise exc


def install(app: Flask) -> None:
    """Apply the checks to every route of ``app`` (idempotent)."""
    if app.extensions.get("tp_webguard"):
        return
    app.extensions["tp_webguard"] = True
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY
    app.before_request(check_request)
    app.register_error_handler(ApiError, _api_error)
    app.register_error_handler(HTTPException, _http_error)
    app.register_error_handler(Exception, _server_error)


def install_blueprint(bp: Blueprint) -> None:
    """The same checks for one blueprint, so a feature is protected in any host app."""
    bp.before_request(check_request)
    bp.register_error_handler(ApiError, _api_error)


# ---------------------------------------------------------------------- body helpers
def body() -> dict[str, Any]:
    """The JSON body as a dict ({} when there is none)."""
    data = request.get_json(silent=True)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ApiError("요청 본문은 JSON 객체여야 합니다.")
    return data


def integer(value: Any, name: str, lo: int, hi: int, default: int | None = None) -> int:
    """An integer in [lo, hi] (clamped). Accepts 5, 5.0 and "5"; refuses 5.5, NaN, 1e400."""
    if value is None or value == "":
        if default is None:
            raise ApiError(f"{name} 값이 필요합니다.")
        return default
    if isinstance(value, bool):
        raise ApiError(f"{name}은 정수여야 합니다.")
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ApiError(f"{name}은 정수여야 합니다.") from None
    if not math.isfinite(num) or not num.is_integer():
        raise ApiError(f"{name}은 정수여야 합니다.")
    return max(lo, min(int(num), hi))


def text(value: Any, name: str, max_len: int, required: bool = False) -> str:
    """A string, stripped and cut to ``max_len``. Non-strings are refused."""
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ApiError(f"{name}은 문자열이어야 합니다.")
    value = value.strip()
    if required and not value:
        raise ApiError(f"{name} 값이 필요합니다.")
    return value[:max_len]
