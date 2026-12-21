"""Serve the science snapshot dashboard locally."""

import argparse
import json
import os
from pathlib import Path
from threading import BoundedSemaphore

from flask import Flask, jsonify, render_template, request

from .demo import demo_snapshot
from .solar import ScienceView, assess


def create_app(snapshot: dict, *, demo=False, transport=None):
    view = ScienceView(snapshot, demo=demo)
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16384
    pending = BoundedSemaphore(1)

    @app.get("/")
    def index():
        return render_template("dashboard.html")

    @app.get("/api/science")
    def overview():
        return jsonify(
            snapshot_id=view.snapshot["snapshot_id"], as_of=view.snapshot["as_of"],
            start=view.snapshot["start"], end=view.snapshot["end"],
            recent_start=view.snapshot["recent_start"], status=view.rank["status"],
            coverage=view.snapshot["coverage"], demo=view.demo,
            solar_configured=bool(os.environ.get("UPSTAGE_API_KEY", "").strip()),
            config=view.rank["config"],
            fields={field: {"status": rows["status"], "period_totals": rows["period_totals"],
                            "rankings": rows["rankings"],
                            "candidates": [view.stats(field, row["term"]) for row in rows["candidates"]]}
                    for field, rows in view.rank["fields"].items()},
        )

    def candidate(values):
        field, term = values.get("field"), values.get("term")
        if (isinstance(field, str) and isinstance(term, str)
                and term in view.candidates.get(field, {})):
            return field, term
        return None

    @app.get("/api/science/topic")
    def topic():
        selected = candidate(request.args)
        if selected is None:
            return jsonify(error="Unknown field or term."), 404
        return jsonify(stats=view.stats(*selected), evidence=view.evidence(*selected),
                       daily=view.trend(*selected))

    @app.post("/api/science/assess")
    def evaluate():
        values = request.get_json(silent=True)
        if not isinstance(values, dict):
            return jsonify(error="JSON object required."), 400
        if values.get("snapshot_id") != view.snapshot["snapshot_id"]:
            return jsonify(error="Snapshot changed. Reload the dashboard."), 409
        selected = candidate(values)
        if selected is None:
            return jsonify(error="Unknown field or term."), 404
        question = values.get("question", "")
        if not isinstance(question, str) or len(question) > 400:
            return jsonify(error="Question must have at most 400 characters."), 400
        if not pending.acquire(blocking=False):
            return jsonify(error="An assessment is already running."), 429
        try:
            return jsonify(assess(view, *selected, question, transport=transport))
        finally:
            pending.release()

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshot", type=Path)
    source.add_argument("--demo", action="store_true")
    parser.add_argument("--port", default=5003, type=int)
    args = parser.parse_args()
    try:
        snapshot = demo_snapshot() if args.demo else json.loads(args.snapshot.read_text(encoding="utf-8"))
        app = create_app(snapshot, demo=args.demo)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Cannot load snapshot: {exc}\n")
    app.run(host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
