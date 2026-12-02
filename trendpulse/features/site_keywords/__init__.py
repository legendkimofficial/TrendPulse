"""Site keywords as an attachable feature (see ``trendpulse/features/__init__.py``).

    site_keywords.install(app)

Independent of any engine: it fetches the page or feed the user names.
API (prefix ``api``, default /api/site):
    GET  {api}/info               whether a language model is configured (no key is ever sent)
    POST {api}  {url, k, llm}     fetch + rank headline keywords
"""
from __future__ import annotations

import os
import threading

from flask import Blueprint, Flask, jsonify, request

from ... import llm
from .. import add_assets
from . import core
from .core import SiteError, analyze

__all__ = ["install", "analyze", "SiteError", "core"]

STATIC = os.path.join(os.path.dirname(__file__), "static")


def install(app: Flask, *, api: str = "/api/site", name: str = "tp_site") -> None:
    bp = Blueprint(name, __name__, static_folder="static", static_url_path="/features/site/static")
    busy = threading.Lock()          # one fetch at a time: the server makes the outbound request

    def bad(msg: str, code: int = 400):
        return jsonify({"error": msg}), code

    @bp.get(f"{api}/info")
    def info():
        return jsonify({"llm": llm.public(llm.provider())})

    @bp.post(api)
    def site():
        body = request.get_json(silent=True) or {}
        url = str(body.get("url", "")).strip()
        if not url:
            return bad("url required")
        if len(url) > 2000:
            return bad("url too long")
        try:
            k = max(5, min(int(body.get("k", 20)), 50))
        except (TypeError, ValueError):
            return bad("k must be an integer")
        use_llm = body.get("llm") in (True, "true", "1", 1, "on")
        if not busy.acquire(blocking=False):
            return bad("다른 사이트를 분석하는 중입니다. 잠시 후 다시 시도하세요.", 429)
        try:
            return jsonify(core.analyze(url, k=k, use_llm=use_llm))   # looked up per call (tests patch it)
        except SiteError as exc:
            return bad(str(exc), exc.status)
        finally:
            busy.release()

    app.register_blueprint(bp)
    add_assets(app, name, STATIC, css=["site.css"], js=["site.js"], data={"api": api})
