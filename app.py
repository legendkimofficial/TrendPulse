"""Trend Pulse dashboard server.

    python app.py            -> http://127.0.0.1:5000
    set ZAI_API_KEY=...      -> GLM agent + GLM keywords for the site panel
    set ANTHROPIC_API_KEY=...-> Claude (LLM_PROVIDER=claude when a GLM key is also set)
    set UPSTAGE_API_KEY=...  -> Solar agent (offline summary when no key is set; see trendpulse/llm.py)
"""
from __future__ import annotations

import os
import threading
from dataclasses import asdict, fields
from datetime import date as _date

from flask import Flask, jsonify, render_template

from trendpulse import llm, webguard
from trendpulse.agent import ask
from trendpulse.data import Article
from trendpulse.engine import EngineConfig, TrendEngine, first_index_on_or_after
from trendpulse.webguard import body as json_body, integer, text
from trendpulse.features import alerts, site_keywords

VERSION = "0.4"
STEP_CHUNK_SNAPSHOTS = 25      # snapshots per lock hold in a long step (see step_in_chunks)
MAX_QUESTION = 1000            # characters sent to the agent (and so to a paid model)
MAX_KEYWORD = 80
DEFAULT_START = "2016-01-01"
# Demo scene used in the presentation: Justice Scalia died on 2016-02-13.
DEMO = {"start_date": "2016-01-01", "warm_steps": 4000, "last_step": 100,
        "keyword": "scalia", "question": "scalia가 왜 순위에 올랐어?"}

_FLOAT_FIELDS = {"c", "threshold", "warmup_factor", "absorb_ratio", "half_life_days", "burst_ratio", "burst_min"}
_BOOL_FIELDS = {"phrases"}
_STR_FIELDS = {"decay_unit"}


def parse_config(body: dict, current: EngineConfig) -> EngineConfig:
    """Build and validate a new config without touching the running engine."""
    names = {f.name for f in fields(EngineConfig)}
    cfg = asdict(current)
    for key, val in body.items():
        if key not in names or val is None or val == "":
            continue
        if key in _BOOL_FIELDS:
            if isinstance(val, bool):
                cfg[key] = val
            elif str(val).lower() in ("true", "1", "on"):
                cfg[key] = True
            elif str(val).lower() in ("false", "0", "off"):
                cfg[key] = False
            else:
                raise ValueError(f"{key} must be true or false")
        elif key in _STR_FIELDS:
            cfg[key] = str(val)
        elif key in _FLOAT_FIELDS:
            cfg[key] = float(val)
        else:
            num = float(val)
            if not num.is_integer():
                raise ValueError(f"{key} must be an integer")
            cfg[key] = int(num)
    return EngineConfig(**cfg).validate()


def create_app(articles: list[Article] | None = None, start_date: str | None = DEFAULT_START) -> Flask:
    if articles is None:
        from trendpulse.data import load_stream
        articles = load_stream()
    app = Flask(__name__, template_folder="web/templates", static_folder="web/static")
    app.json.ensure_ascii = False
    webguard.install(app)              # Host allow-list, JSON-only writes, 64 KB bodies, JSON errors
    engine = TrendEngine(articles)
    engine.reset(start_date=start_date)
    lock = threading.Lock()
    epoch = [0]                        # bumped on every restart; a chunked step stops when it changes
    app.config["ENGINE"] = engine
    # feature modules (trendpulse/features): their own routes, JS and CSS
    app.config["ALERTS"] = alerts.install(app, alerts.TrendEngineSource(engine), lock)
    site_keywords.install(app)

    def bad(msg: str, code: int = 400):
        return jsonify({"error": msg}), code

    @app.get("/")
    def index():
        return render_template("index.html", version=VERSION)

    @app.get("/api/state")
    def state():
        with lock:
            return jsonify(engine.state())

    def step_in_chunks(n: int) -> None:
        """Advance ``n`` articles holding the lock for at most STEP_CHUNK_SNAPSHOTS snapshots at
        a time, so a large step (or expensive settings) does not freeze every other request.
        Stops early if someone restarts the stream meanwhile."""
        with lock:
            start_epoch = epoch[0]
            chunk = max(1, STEP_CHUNK_SNAPSHOTS * engine.config.snapshot_every)
        done = 0
        while done < n:
            with lock:
                if epoch[0] != start_epoch:
                    return
                got = engine.step(min(chunk, n - done))
            if got == 0:
                return
            done += got

    @app.post("/api/step")
    def step():
        n = integer(json_body().get("n"), "n", 1, 20000, default=50)
        step_in_chunks(n)
        with lock:
            return jsonify(engine.state())

    @app.post("/api/reset")
    def reset():
        body = json_body()
        start = text(body.get("start_date"), "start_date", 10) or DEFAULT_START
        try:
            _date.fromisoformat(start)
        except ValueError:
            return bad("start_date must be YYYY-MM-DD")
        with lock:
            try:
                config = parse_config(body, engine.config)
            except (TypeError, ValueError, OverflowError) as exc:
                return bad(str(exc))          # engine state untouched
            engine.reset(config, start_date=start)
            epoch[0] += 1
            return jsonify(engine.state())

    @app.post("/api/demo")
    def demo():
        """Restore the presentation scene: default settings, 2016-02-16, 'scalia'."""
        with lock:
            epoch[0] += 1
            engine.reset(EngineConfig(), start_date=DEMO["start_date"])
            engine.step(DEMO["warm_steps"])
            engine.step(DEMO["last_step"])      # small last step -> realistic rank changes
            return jsonify({**engine.state(), "demo": DEMO})

    @app.post("/api/seek")
    def seek():
        """Jump the stream to a date (timeline click). Forward & near: steps through the
        articles; otherwise restarts at that date with the current settings."""
        date = text(json_body().get("date"), "date", 10)
        try:
            _date.fromisoformat(date)
        except ValueError:
            return bad("date must be YYYY-MM-DD")
        with lock:                     # same rule as TrendEngine.seek, but the forward walk is chunked
            target = max(0, min(first_index_on_or_after(engine.articles, date), len(engine.articles) - 1))
            forward = target - engine.pos + 1
            if not (target > engine.now and target - engine.pos <= engine.SEEK_FORWARD_MAX):
                engine.reset(start_date=date)
                epoch[0] += 1
                return jsonify({**engine.state(), "seek": "reset"})
        step_in_chunks(forward)
        with lock:
            return jsonify({**engine.state(), "seek": "stepped"})

    @app.get("/api/timeline")
    def timeline():
        return jsonify(engine.timeline())

    @app.get("/api/keyword/<path:word>")
    def keyword(word: str):
        with lock:
            return jsonify(engine.keyword_detail(word[:MAX_KEYWORD]))

    @app.post("/api/track")
    def track():
        w = text(json_body().get("keyword"), "keyword", MAX_KEYWORD).lower()
        if not w:
            return bad("keyword required")
        with lock:
            ok, msg = engine.track(w, pinned=True)
            detail = engine.keyword_detail(w)
        return jsonify({**detail, "track_ok": ok, "track_message": msg}), (200 if ok else 409)

    @app.post("/api/ask")
    def ask_agent():
        body = json_body()
        q = text(body.get("question"), "question", MAX_QUESTION)
        if not q:
            return bad("question required")
        kw = text(body.get("keyword"), "keyword", MAX_KEYWORD) or None
        # The agent takes the lock per tool call, so slow model calls don't block the stream.
        return jsonify(ask(engine, q, kw, lock=lock))

    @app.get("/api/info")
    def info():
        prov = llm.public(llm.provider())
        return jsonify({
            "version": VERSION,
            "articles": len(articles), "first_date": articles[0].date, "last_date": articles[-1].date,
            "llm": prov,
            # kept for older front-ends
            "solar_enabled": prov["name"] == "solar",
            "solar_model": prov["model"] if prov["name"] == "solar" else os.environ.get("UPSTAGE_MODEL", "solar-pro2"),
            "demo": DEMO,
        })

    return app


if __name__ == "__main__":
    application = create_app()
    port = int(os.environ.get("PORT", "5000"))
    n = len(application.config["ENGINE"].articles)
    print(f"Trend Pulse: http://127.0.0.1:{port}  (articles: {n:,})")
    application.run(host="127.0.0.1", port=port, debug=False, threaded=True)
