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

from flask import Blueprint, Flask, jsonify

from ... import llm, webguard
from ...webguard import body as json_body, integer, text
from .. import add_assets
from . import core
from .core import SiteError, analyze

__all__ = ["install", "analyze", "SiteError", "core"]

STATIC = os.path.join(os.path.dirname(__file__), "static")


def install(app: Flask, *, api: str = "/api/site", name: str = "tp_site",
            allow_network: bool = True) -> None:
    bp = Blueprint(name, __name__, static_folder="static", static_url_path="/features/site/static")
    webguard.install_blueprint(bp)
    busy = threading.Lock()          # one fetch at a time: the server makes the outbound request

    def bad(msg: str, code: int = 400):
        return jsonify({"error": msg}), code

    @bp.get(f"{api}/info")
    def info():
        return jsonify({"llm": llm.public(llm.provider() if allow_network else None),
                        "enabled": allow_network,
                        "reason": None if allow_network else "고정 스냅샷 모드에서는 외부 사이트를 조회하지 않습니다."})

    @bp.post(api)
    def site():
        body = json_body()
        if not allow_network:
            return bad("고정 스냅샷 모드에서는 외부 사이트를 조회하지 않습니다.", 403)
        url = text(body.get("url"), "url", 2001)
        if not url:
            return bad("url required")
        if len(url) > 2000:
            return bad("url too long")
        k = integer(body.get("k"), "k", 5, 50, default=20)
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
