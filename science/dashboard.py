"""Serve the science snapshot dashboard locally."""

import argparse
import json
from functools import lru_cache
from pathlib import Path
from threading import BoundedSemaphore, Lock

from flask import Flask, jsonify, render_template, request

from .demo import demo_snapshot
from .solar import ScienceView, assess, compare_field


def create_app(snapshot: dict, *, demo=False, transport=None, latest_dir=None):
    initial = ScienceView(snapshot, demo=demo)
    key = ""
    key_lock = Lock()

    @lru_cache(maxsize=2)
    def load_view(path):
        return ScienceView(json.loads(path.read_text(encoding="utf-8")))

    def views():
        latest = None
        if latest_dir is not None:
            for directory in sorted(latest_dir.glob("run-*"), reverse=True):
                if not (directory / "surges.json").is_file():
                    continue
                view = load_view(directory / "snapshot.json")
                if latest is None:
                    latest = view
                if view.snapshot["status"] == "ready" and view.snapshot["works"]:
                    return view, latest
        return latest or initial, latest

    def current_view():
        return views()[0]
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16384
    app.config["TRUSTED_HOSTS"] = ["localhost", "127.0.0.1", "[::1]"]
    pending = BoundedSemaphore(1)

    @app.after_request
    def private_api(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/science/solar-key")
    def set_solar_key():
        nonlocal key
        if request.headers.get("Origin") not in (None, request.host_url.rstrip("/")):
            return jsonify(error="Local dashboard origin required."), 403
        values = request.get_json(silent=True)
        submitted = values.get("key") if isinstance(values, dict) else None
        if (not isinstance(submitted, str) or len(submitted) > 512
                or any(not 33 <= ord(char) <= 126 for char in submitted.strip())):
            return jsonify(error="Invalid key input."), 400
        with key_lock:
            key = submitted.strip()
            configured = bool(key)
        return jsonify(solar_configured=configured)

    @app.get("/")
    def index():
        return render_template("dashboard.html")

    @app.get("/api/science")
    def overview():
        view, latest = views()
        with key_lock:
            configured = bool(key)
        return jsonify(
            snapshot_id=view.snapshot["snapshot_id"], as_of=view.snapshot["as_of"],
            latest_collection=({"as_of": latest.snapshot["as_of"], "status": latest.rank["status"],
                                "snapshot_id": latest.snapshot["snapshot_id"]} if latest else None),
            start=view.snapshot["start"], end=view.snapshot["end"],
            recent_start=view.snapshot["recent_start"], status=view.rank["status"],
            coverage=view.snapshot["coverage"], demo=view.demo,
            solar_configured=configured,
            config=view.rank["config"],
            fields={field: {"status": rows["status"], "period_totals": rows["period_totals"],
                            "rankings": rows["rankings"],
                            "candidates": [view.stats(field, row["term"]) for row in rows["candidates"]]}
                    for field, rows in view.rank["fields"].items()},
        )

    def candidate(view, values):
        field, term = values.get("field"), values.get("term")
        if (isinstance(field, str) and isinstance(term, str)
                and term in view.candidates.get(field, {})):
            return field, term
        return None

    @app.get("/api/science/topic")
    def topic():
        view = current_view()
        if request.args.get("snapshot_id", view.snapshot["snapshot_id"]) != view.snapshot["snapshot_id"]:
            return jsonify(error="Snapshot changed. Reload the dashboard."), 409
        selected = candidate(view, request.args)
        if selected is None:
            return jsonify(error="Unknown field or term."), 404
        return jsonify(stats=view.stats(*selected), evidence=view.evidence(*selected),
                       daily=view.trend(*selected))

    @app.post("/api/science/assess")
    def evaluate():
        values = request.get_json(silent=True)
        if not isinstance(values, dict):
            return jsonify(error="JSON object required."), 400
        view = current_view()
        if values.get("snapshot_id") != view.snapshot["snapshot_id"]:
            return jsonify(error="Snapshot changed. Reload the dashboard."), 409
        comparison = values.get("mode") == "compare_field"
        field = values.get("field")
        if comparison:
            if not isinstance(field, str) or not view.candidates.get(field):
                return jsonify(error="No candidates available for this field."), 404
        else:
            selected = candidate(view, values)
            if selected is None:
                return jsonify(error="Unknown field or term."), 404
        question = values.get("question", "")
        if not isinstance(question, str) or len(question) > 400:
            return jsonify(error="Question must have at most 400 characters."), 400
        if not pending.acquire(blocking=False):
            return jsonify(error="An assessment is already running."), 429
        try:
            with key_lock:
                active_key = key
            if comparison:
                return jsonify(compare_field(view, field, transport=transport, api_key=active_key))
            return jsonify(assess(view, *selected, question, transport=transport, api_key=active_key))
        finally:
            pending.release()

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshot", type=Path)
    source.add_argument("--demo", action="store_true")
    source.add_argument("--latest-dir", type=Path)
    parser.add_argument("--port", default=5003, type=int)
    args = parser.parse_args()
    try:
        if args.demo:
            snapshot = demo_snapshot()
        elif args.snapshot:
            snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
        else:
            from datetime import datetime, timezone
            from .data import build_snapshot
            from .pipeline import _dates
            _, end = _dates(None, None)
            snapshot = build_snapshot([], end, datetime.now(timezone.utc).isoformat())
        app = create_app(snapshot, demo=args.demo, latest_dir=args.latest_dir)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Cannot load snapshot: {exc}\n")
    app.run(host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
