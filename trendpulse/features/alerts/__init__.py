"""Keyword alerts as an attachable feature (see ``trendpulse/features/__init__.py``).

    book = alerts.install(app, alerts.TrendEngineSource(engine), lock)

API (prefix ``api``, default /api/alerts):
    GET    {api}/info              which parser will be used (no key is ever sent)
    POST   {api}/parse  {text}     sentence -> validated rule to show the user; arms nothing
    POST   {api}/rules  {rule}     arm a rule the user confirmed
    DELETE {api}/rules/<id>
    GET    {api}?since=<alert id>  rules + alerts newer than ``since``
"""
from __future__ import annotations

import os
import threading

from flask import Blueprint, Flask, jsonify, request

from ... import llm
from .. import add_assets
from .core import AlertBook, Rule, RuleError, describe, parse, validate
from .source import AlertSource, TrendEngineSource

__all__ = ["install", "AlertBook", "AlertSource", "TrendEngineSource", "Rule", "RuleError",
           "describe", "parse", "validate"]

STATIC = os.path.join(os.path.dirname(__file__), "static")


def install(app: Flask, source, lock: threading.Lock | None = None, *,
            api: str = "/api/alerts", name: str = "tp_alerts") -> AlertBook:
    """Attach alerts to ``app``. ``source`` implements ``AlertSource``; ``lock`` is the one the
    host holds while it steps the engine (alerts are evaluated inside the engine's step)."""
    lock = lock or threading.Lock()
    book = AlertBook(source).attach()
    bp = Blueprint(name, __name__, static_folder="static", static_url_path="/features/alerts/static")

    def bad(msg: str, code: int = 400):
        return jsonify({"error": msg}), code

    @bp.get(f"{api}/info")
    def info():
        return jsonify({"llm": llm.public(llm.provider()), "top_max": source.top_max})

    @bp.post(f"{api}/parse")
    def parse_text():
        body = request.get_json(silent=True) or {}
        text = str(body.get("text", ""))[:500]
        use_llm = body.get("llm", True) not in (False, "false", "0", 0)
        try:
            return jsonify(parse(text, source.top_max, book.vocab, use_llm=use_llm))
        except RuleError as exc:
            return bad(str(exc))

    @bp.post(f"{api}/rules")
    def add_rule():
        body = request.get_json(silent=True) or {}
        raw = body.get("rule")
        if not isinstance(raw, dict):
            return bad("rule required")
        try:
            since = int(body.get("since", 0) or 0)
        except (TypeError, ValueError):
            return bad("since must be an integer")
        with lock:
            try:
                rule, warnings = book.add(raw)
            except RuleError as exc:
                return bad(str(exc))
            return jsonify({**book.public(since), "added": rule.id, "warnings": warnings})

    @bp.delete(f"{api}/rules/<int:rule_id>")
    def remove_rule(rule_id: int):
        with lock:
            if not book.remove(rule_id):
                return bad("no such rule", 404)
            return jsonify(book.public(1 << 60))

    @bp.get(api)
    def list_alerts():
        try:
            since = int(request.args.get("since", 0))
        except ValueError:
            return bad("since must be an integer")
        with lock:
            return jsonify(book.public(since))

    app.register_blueprint(bp)
    add_assets(app, name, STATIC, css=["alerts.css"], js=["alerts.js"], data={"api": api})
    app.extensions[name] = book
    return book
