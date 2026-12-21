"""Compare snapshot-bound science assessments with reviewed labels."""

import argparse
from collections import Counter
import json
from pathlib import Path

from .demo import demo_snapshot
from .pipeline import write_new
from .solar import VERDICTS, ScienceView, assess

DEMO_CASES = [
    {"field": "materials-science", "term": "solid-state battery", "expected": "hot_topic"},
    {"field": "materials-science", "term": "quasiparticle", "expected": "watch"},
    {"field": "environmental-science", "term": "methane satellite", "expected": "hot_topic"},
    {"field": "environmental-science", "term": "isotope tracer", "expected": "insufficient_evidence"},
]


def evaluate(view, reviews, *, transport=None):
    rows = []
    counts = Counter()
    for review in reviews:
        field, term, expected = (review[key] for key in ("field", "term", "expected"))
        if expected not in VERDICTS:
            raise ValueError(f"Unknown review label: {expected}")
        if term not in view.candidates.get(field, {}):
            counts["candidate_missing"] += 1
            rows.append({**review, "mode": "not_run", "actual": None, "matched": False})
            continue
        result = assess(view, field, term, transport=transport)
        actual = result["verdict"]
        counts[result["mode"]] += 1
        if actual != expected:
            counts["label_mismatch"] += 1
        if actual == "hot_topic" and expected == "hot_topic":
            counts["hot_match"] += 1
        if actual == "hot_topic" and expected != "hot_topic":
            counts["hot_false_positive"] += 1
        if actual != "hot_topic" and expected == "hot_topic":
            counts["hot_miss"] += 1
        rows.append({**review, "actual": actual, "mode": result["mode"],
                     "matched": actual == expected, "warning": result["warning"],
                     "citation_ids": [citation["work_id"] for citation in result["citations"]]})
    return {"snapshot_id": view.snapshot["snapshot_id"], "as_of": view.snapshot["as_of"],
            "dataset": "synthetic_demo" if view.demo else "reviewed_snapshot",
            "counts": dict(sorted(counts.items())), "cases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("--demo", action="store_true")
    selector.add_argument("--snapshot", type=Path)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.output.exists():
            raise ValueError("Output already exists.")
        if args.demo:
            view = ScienceView(demo_snapshot(), demo=True)
            reviews = DEMO_CASES
        else:
            if args.reviews is None:
                raise ValueError("Supply --reviews for a real snapshot.")
            view = ScienceView(json.loads(args.snapshot.read_text(encoding="utf-8")))
            reviewed = json.loads(args.reviews.read_text(encoding="utf-8"))
            if reviewed["snapshot_id"] != view.snapshot["snapshot_id"]:
                raise ValueError("Review labels must identify the same snapshot.")
            reviews = reviewed["cases"]
        report = evaluate(view, reviews)
        write_new(args.output, report)
        print(json.dumps(report["counts"], ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
