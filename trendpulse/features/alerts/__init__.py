"""Keyword alerts as an attachable feature (see ``trendpulse/features/__init__.py``).

    book = alerts.install(app, alerts.TrendEngineSource(engine), lock)

API (prefix ``api``, default /api/alerts):
    GET    {api}/info              which parser will be used (no key is ever sent)
    POST   {api}/parse  {text}     sentence -> validated rule to show the user; arms nothing
    POST   {api}/backtest {rule, days}  preview: what the rule would have done in the last days
    POST   {api}/rules  {rule}     arm a rule the user confirmed
    POST   {api}/rules/<id>/pause {paused}   snooze / resume
    DELETE {api}/rules/<id>
    GET    {api}?since=<alert id>  rules + alerts newer than ``since``
"""
from __future__ import annotations

import os
import threading

from flask import Blueprint, Flask, jsonify, request

from ... import llm, webguard
from ...webguard import body as json_body, integer, text
from .. import add_assets
from .core import AlertBook, Rule, RuleError, backtest, describe, parse, validate
from .source import AlertSource, TrendEngineSource

__all__ = ["install", "AlertBook", "AlertSource", "TrendEngineSource", "Rule", "RuleError",
           "backtest", "describe", "parse", "validate"]

STATIC = os.path.join(os.path.dirname(__file__), "static")


def install(app: Flask, source, lock: threading.Lock | None = None, *,
            api: str = "/api/alerts", name: str = "tp_alerts", allow_llm: bool = True) -> AlertBook:
    """Attach alerts to ``app``. ``source`` implements ``AlertSource``; ``lock`` is the one the
    host holds while it steps the engine (alerts are evaluated inside the engine's step)."""
    lock = lock or threading.Lock()
    book = AlertBook(source).attach()
    bp = Blueprint(name, __name__, static_folder="static", static_url_path="/features/alerts/static")
    webguard.install_blueprint(bp)

    def bad(msg: str, code: int = 400):
        return jsonify({"error": msg}), code

    @bp.get(f"{api}/info")
    def info():
        return jsonify({"llm": llm.public(llm.provider() if allow_llm else None), "top_max": source.top_max,
                        "preview": callable(getattr(source, "replay", None)),
                        "monitoring": getattr(source, "monitoring", True),
                        "description": getattr(source, "description", None),
                        "examples": getattr(source, "examples", None)})

    def check_source(raw):
        check = getattr(source, "validate_rule", None)
        if check is not None:
            check(raw)

    @bp.post(f"{api}/parse")
    def parse_text():
        body = json_body()
        sentence = text(body.get("text"), "text", 500)
        use_llm = allow_llm and body.get("llm", True) not in (False, "false", "0", 0)
        try:
            with lock:
                vocab = book.vocab
            result = parse(sentence, source.top_max, vocab, use_llm=use_llm)
            with lock:
                check_source(result["rule"])
            return jsonify(result)
        except RuleError as exc:
            return bad(str(exc))

    preview_busy = threading.Lock()

    @bp.post(f"{api}/backtest")
    def preview():
        """Replays a copy of the stream; the live engine is locked only while the copy is set up."""
        body = json_body()
        raw = body.get("rule")
        if not isinstance(raw, dict):
            return bad("rule required")
        days = integer(body.get("days"), "days", 1, 90, default=30)
        if not preview_busy.acquire(blocking=False):
            return bad("다른 미리보기를 계산하는 중입니다.", 429)
        try:
            with lock:
                replay = getattr(source, "replay", None)
                if replay is None:
                    return bad("이 엔진은 미리보기를 지원하지 않습니다.", 501)
                try:
                    plan = replay(days)
                except ValueError as exc:
                    return bad(f"아직 미리볼 수 없습니다: {exc}", 409)
            # the copy is private to this request: no lock while it plays
            try:
                return jsonify(backtest(_Planned(plan), raw, days))
            except RuleError as exc:
                return bad(str(exc))
        finally:
            preview_busy.release()

    @bp.post(f"{api}/rules/<int:rule_id>/pause")
    def pause_rule(rule_id: int):
        paused = json_body().get("paused", True) not in (False, "false", "0", 0)
        with lock:
            if not book.pause(rule_id, paused):
                return bad("no such rule", 404)
            return jsonify(book.public(1 << 60))

    @bp.post(f"{api}/rules")
    def add_rule():
        body = json_body()
        raw = body.get("rule")
        if not isinstance(raw, dict):
            return bad("rule required")
        since = integer(body.get("since"), "since", 0, 2 ** 53, default=0)
        with lock:
            try:
                validated, _ = validate(raw, source.top_max, book.vocab)
                check_source(vars(validated))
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
        since = integer(request.args.get("since"), "since", 0, 2 ** 53, default=0)
        with lock:
            return jsonify(book.public(since))

    app.register_blueprint(bp)
    add_assets(app, name, STATIC, css=["alerts.css"], js=["alerts.js"], data={"api": api})
    app.extensions[name] = book
    return book


class _Planned:
    """Hands an already prepared replay to ``backtest`` (prepared under the engine lock)."""

    def __init__(self, plan):
        self._plan = plan

    def replay(self, days):
        return self._plan

