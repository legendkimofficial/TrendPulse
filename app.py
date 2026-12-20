"""Trend Pulse dashboard server.

    python app.py                              -> http://127.0.0.1:5000 (EurekAlert! science stream)
    set TRENDPULSE_DATASET=huffpost-science    -> HuffPost SCIENCE category only
    set TRENDPULSE_DATASET=huffpost            -> HuffPost, all categories (v0.4 stream)
    set UPSTAGE_API_KEY=...                    -> enables the Solar agent (offline summary otherwise)
"""
from __future__ import annotations

import os
import threading
from dataclasses import asdict, fields
from datetime import date as _date, timedelta

from flask import Flask, jsonify, render_template, request

from trendpulse.agent import ask
from trendpulse.cases import GENERAL_EVENTS, SCIENCE_EVENTS
from trendpulse.data import Article, DatasetInfo, dataset_info, first_index_on_or_after
from trendpulse.engine import EngineConfig, TrendEngine

VERSION = "0.5-science"
DATASET_DEFAULT = "dataset-default"   # create_app(start_date=...) sentinel: the dataset's default start
DEMO_LAST_STEP = 100        # small last step -> realistic rank changes on the demo screen

# Start-date presets of the toolbar, per data scope: (date, label).
PRESETS = {
    "science": [
        ("2009-04-01", "2009-04 신종플루"), ("2011-03-01", "2011-03 동일본 대지진·후쿠시마"),
        ("2012-07-01", "2012-07 힉스 입자·큐리오시티"), ("2014-08-01", "2014-08 에볼라·혜성 착륙"),
        ("2016-01-01", "2016-01 중력파·지카"), ("2017-10-01", "2017-10 중성자별 병합"),
        ("2019-04-01", "2019-04 블랙홀 사진"),
        ("2020-01-01", "2020-01 코로나19"), ("2022-05-01", "2022-05 엠폭스·제임스웹"),
        ("2024-03-15", "2024-03 북미 개기일식"),
    ],
    "general": [
        ("2012-10-15", "2012-10 미국 대선·허리케인 샌디"), ("2014-08-01", "2014-08 퍼거슨 시위·에볼라"),
        ("2016-01-01", "2016-01 미국 대선 경선"), ("2016-10-15", "2016-10 미국 대선"),
        ("2017-01-10", "2017-01 트럼프 취임"), ("2020-01-01", "2020-01 코로나19 (희소 구간)"),
        ("2022-01-01", "2022-01 우크라이나 (희소 구간)"),
    ],
}

_FLOAT_FIELDS = {"c", "threshold", "warmup_factor", "absorb_ratio", "half_life_days", "burst_ratio", "burst_min"}
_BOOL_FIELDS = {"phrases", "burst_volume_norm"}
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


def create_app(articles: list[Article] | None = None, start_date: str | None = DATASET_DEFAULT,
               dataset: str | DatasetInfo | None = None) -> Flask:
    """``dataset``: a name from trendpulse.data.DATASETS (default: TRENDPULSE_DATASET or
    eurekalert). With ``articles`` given (tests) it only selects labels, events and demo."""
    ds = dataset if isinstance(dataset, DatasetInfo) else dataset_info(dataset)
    if articles is None:
        from trendpulse.data import load_stream
        articles = load_stream(dataset=ds.name)
    demo_scene = dict(ds.demo)
    default_start = ds.default_start
    if start_date == DATASET_DEFAULT:
        start_date = default_start
    app = Flask(__name__, template_folder="web/templates", static_folder="web/static")
    app.json.ensure_ascii = False
    events = SCIENCE_EVENTS if ds.scope == "science" else GENERAL_EVENTS
    engine = TrendEngine(articles, events=events)
    engine.dataset_label, engine.dataset_scope = ds.label, ds.scope   # read by the agent
    engine.reset(start_date=start_date)
    lock = threading.Lock()
    app.config["ENGINE"] = engine
    app.config["DATASET"] = ds

    def bad(msg: str, code: int = 400):
        return jsonify({"error": msg}), code

    @app.get("/")
    def index():
        presets = PRESETS[ds.scope]
        return render_template("index.html", version=VERSION, ds=ds, presets=presets,
                               default_start=default_start, demo=demo_scene,
                               first_date=articles[0].date, last_date=articles[-1].date)

    @app.get("/api/state")
    def state():
        with lock:
            return jsonify(engine.state())

    @app.post("/api/step")
    def step():
        body = request.get_json(silent=True) or {}
        try:
            n = int(body.get("n", 50))
        except (TypeError, ValueError):
            return bad("n must be an integer")
        n = max(1, min(n, 20000))
        with lock:
            engine.step(n)
            return jsonify(engine.state())

    @app.post("/api/reset")
    def reset():
        body = request.get_json(silent=True) or {}
        with lock:
            try:
                config = parse_config(body, engine.config)
            except (TypeError, ValueError, OverflowError) as exc:
                return bad(str(exc))          # engine state untouched
            start = str(body.get("start_date") or default_start)
            engine.reset(config, start_date=start)
            return jsonify(engine.state())

    @app.post("/api/demo")
    def demo():
        """Restore the presentation scene of the dataset (default settings, a fixed
        date and keyword; e.g. EurekAlert! 2017-10-16 'neutron')."""
        with lock:
            engine.reset(EngineConfig(), start_date=demo_scene.get("start_date"))
            # stop after the last article of until_date (the whole day is shown)
            until = _date.fromisoformat(demo_scene["until_date"]) + timedelta(days=1)
            target = first_index_on_or_after(articles, until.isoformat())
            steps = max(0, target - engine.pos)
            if steps > DEMO_LAST_STEP:
                engine.step(steps - DEMO_LAST_STEP)
            engine.step(min(steps, DEMO_LAST_STEP) or 1)
            return jsonify({**engine.state(), "demo": demo_scene})

    @app.post("/api/seek")
    def seek():
        """Jump the stream to a date (timeline click). Forward & near: steps through the
        articles; otherwise restarts at that date with the current settings."""
        body = request.get_json(silent=True) or {}
        date = str(body.get("date", "")).strip()
        try:
            _date.fromisoformat(date)
        except ValueError:
            return bad("date must be YYYY-MM-DD")
        with lock:
            how = engine.seek(date)
            return jsonify({**engine.state(), "seek": how})

    @app.get("/api/timeline")
    def timeline():
        return jsonify(engine.timeline())

    @app.get("/api/keyword/<path:word>")
    def keyword(word: str):
        with lock:
            return jsonify(engine.keyword_detail(word))

    @app.post("/api/track")
    def track():
        body = request.get_json(silent=True) or {}
        w = str(body.get("keyword", "")).strip().lower()
        if not w:
            return bad("keyword required")
        with lock:
            ok, msg = engine.track(w, pinned=True)
            detail = engine.keyword_detail(w)
        return jsonify({**detail, "track_ok": ok, "track_message": msg}), (200 if ok else 409)

    @app.post("/api/ask")
    def ask_agent():
        body = request.get_json(silent=True) or {}
        q = str(body.get("question", "")).strip()
        if not q:
            return bad("question required")
        # The agent takes the lock per tool call, so slow Solar calls don't block the stream.
        return jsonify(ask(engine, q, body.get("keyword"), lock=lock))

    @app.get("/api/info")
    def info():
        return jsonify({
            "version": VERSION,
            "dataset": {"name": ds.name, "label": ds.label, "source": ds.source, "scope": ds.scope},
            "articles": len(articles), "first_date": articles[0].date, "last_date": articles[-1].date,
            "solar_enabled": bool(os.environ.get("UPSTAGE_API_KEY")),
            "solar_model": os.environ.get("UPSTAGE_MODEL", "solar-pro2"),
            "demo": demo_scene,
        })

    return app


if __name__ == "__main__":
    application = create_app()
    port = int(os.environ.get("PORT", "5000"))
    n = len(application.config["ENGINE"].articles)
    label = application.config["DATASET"].label
    print(f"Trend Pulse: http://127.0.0.1:{port}  ({label}, articles: {n:,})")
    application.run(host="127.0.0.1", port=port, debug=False, threaded=True)
