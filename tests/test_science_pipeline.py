from dataclasses import asdict
from datetime import date
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from scripts import science_pipeline as cli
from trendpulse.science_data import (Record, build_snapshot, normalize_press_releases,
                                     parse_arxiv, parse_europe_pmc, parse_openalex)

START, END = "2026-01-01", "2026-01-14"
FIRST, LATER = "2026-01-15T00:00:00Z", "2026-01-16T00:00:00Z"


def record(source, record_id, day, identifiers=(), title="Solid-state batteries"):
    return Record(source, record_id, title, "", "materials-science", "Materials Science",
                  "article", day, "publication", "day", "https://example.org/paper", identifiers)


def batch(source, records, observed=FIRST, **options):
    return {"source": source, "observed_at": observed, "start": START, "end": END,
            "status": "complete", "records": [asdict(r) for r in records], **options}


class SciencePipelineTests(unittest.TestCase):
    def test_provider_normalization(self):
        entry = ET.fromstring(
            '<entry xmlns="http://www.w3.org/2005/Atom" xmlns:a="http://arxiv.org/schemas/atom">'
            '<id>https://arxiv.org/abs/2601.00001v2</id><title>Li-ion   cells</title>'
            '<published>2026-01-03T06:00:00Z</published><summary>CO₂ tests</summary>'
            '<a:primary_category term="cond-mat.mtrl-sci"/></entry>'
        )
        arxiv = parse_arxiv(entry, FIRST)
        self.assertEqual((arxiv.identifiers, arxiv.event_date, arxiv.abstract),
                         (("arxiv:2601.00001",), "2026-01-03", "CO₂ tests"))
        epmc = parse_europe_pmc({
            "source": "PPR", "id": "PPR123", "title": "CO₂", "abstractText": "<p>Cells</p>",
            "firstPublicationDate": "2026-01-05", "doi": "https://doi.org/10.1234/Pre",
            "versionList": {"version": [{"source": "PPR", "id": "PPR122"}]},
        }, FIRST)
        self.assertEqual(epmc.abstract, "Cells")
        self.assertIn("epmc:PPR:PPR122", epmc.identifiers)
        oa = parse_openalex({
            "id": "https://openalex.org/W123", "title": "Materials", "type": "article",
            "primary_topic": {"domain": {"display_name": "Physical Sciences"},
                              "field": {"display_name": "Materials Science"}},
            "abstract_inverted_index": {"cells": [1], "New": [0]},
            "locations": [{"landing_page_url": "https://arxiv.org/abs/2601.00001v3"}],
            "publication_date": "2026-01-01", "publication_date_precision": "month",
        }, FIRST)
        self.assertEqual((oa.abstract, oa.identifiers, oa.date_precision),
                         ("New cells", ("arxiv:2601.00001",), "month"))

    def test_deduplication_observation_cutoff_and_ambiguous_title(self):
        first = record("arxiv", "2601.00001v1", "2026-01-03")
        revised = record("arxiv", "2601.00001v2", "2026-01-03")
        linked = record("openalex", "W1", "2026-01-08", ("arxiv:2601.00001", "doi:10.1234/w1"))
        journal = record("europe_pmc", "MED:1", "2026-01-10", ("doi:10.1234/w1",))
        similar = record("openalex", "W2", "2026-01-12")
        batches = [batch("arxiv", [first]), batch("arxiv", [first, revised], LATER),
                   batch("openalex", [linked, similar]), batch("europe_pmc", [journal])]
        original = build_snapshot(batches, date.fromisoformat(END), FIRST)
        current = build_snapshot(batches, date.fromisoformat(END), LATER)
        self.assertEqual(current, build_snapshot(list(reversed(batches)), date.fromisoformat(END), LATER))
        self.assertEqual(len(original["works"]), 2)
        self.assertEqual(len(current["works"]), 2)
        linked_work = next(w for w in current["works"] if w["id"].startswith("arxiv:"))
        self.assertEqual([r["source_id"] for r in linked_work["evidence"]],
                         ["2601.00001v1", "2601.00001v2", "MED:1", "W1"])
        self.assertEqual(linked_work["evidence"][0]["first_observed_at"], FIRST)
        self.assertEqual(current["field_totals"]["materials-science"], {"previous": 1, "recent": 1})
        self.assertEqual(len(current["review_candidates"]), 1)

    def test_excludes_incomplete_coverage_and_low_precision_events(self):
        uncertain = asdict(record("arxiv", "2601.00002", "2026-01-01"))
        uncertain["date_precision"] = "month"
        complete = batch("arxiv", [])
        complete["records"] = [uncertain]
        partial = batch("openalex", [record("openalex", "W1", "2026-01-09")])
        partial["status"] = "incomplete"
        result = build_snapshot([complete, partial], date.fromisoformat(END), FIRST)
        self.assertEqual(result["active_sources"], ["arxiv"])
        self.assertEqual(result["works"], [])
        self.assertEqual(build_snapshot([partial], date.fromisoformat(END), FIRST)["status"],
                         "collection_gap")

    def test_reviewed_relationship_only_applies_after_observation(self):
        rows = [record("openalex", "W1", "2026-01-03", ("doi:10.1234/pre",)),
                record("openalex", "W2", "2026-01-10", ("doi:10.1234/journal",))]
        links = [{"left": "doi:10.1234/pre", "right": "doi:10.1234/journal",
                  "observed_at": LATER, "evidence_url": "https://example.org/relationship"}]
        batches = [batch("openalex", rows)]
        self.assertEqual(len(build_snapshot(batches, date.fromisoformat(END), FIRST, links)["works"]), 2)
        self.assertEqual(len(build_snapshot(batches, date.fromisoformat(END), LATER, links)["works"]), 1)

    def test_pagination_and_cli(self):
        rows = [{"source": "PPR", "id": f"PPR{i}", "title": f"Study {i}",
                 "firstPublicationDate": "2026-01-09"} for i in range(2)]
        replies = [{"hitCount": 2, "nextCursorMark": "next",
                    "resultList": {"result": [rows[0]]}},
                   {"hitCount": 2, "resultList": {"result": [rows[1]]}}]
        with patch.object(cli, "fetch", side_effect=[json.dumps(x).encode() for x in replies]) as fetch, \
             patch.object(cli, "utc_now", return_value=cli.utc_time(FIRST)):
            result = cli.collect("europe_pmc", date.fromisoformat(START), date.fromisoformat(END), 2)
        self.assertEqual(fetch.call_args_list[1].args[1]["cursorMark"], "next")
        self.assertEqual(result["status"], "complete")
        with TemporaryDirectory() as directory:
            source = Path(directory) / "batch.json"
            target = Path(directory) / "snapshot.json"
            cli.write_new(source, result)
            command = [sys.executable, "scripts/science_pipeline.py", "snapshot", "--end", END,
                       "--as-of", FIRST, "--output", str(target), str(source)]
            subprocess.run(command, check=True, capture_output=True)
            self.assertEqual(len(json.loads(target.read_text())["works"]), 2)
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
        with patch.object(cli, "fetch", return_value=json.dumps(replies[0]).encode()):
            result = cli.collect("europe_pmc", date.fromisoformat(START), date.fromisoformat(END), 1)
        self.assertEqual(result["status"], "incomplete")

    def test_historical_release_remains_a_separate_signal(self):
        data = {"date": "2025-03-31", "title": "New materials", "doi": "10.1234/work"}
        releases = list(normalize_press_releases([{"euid": "1", **data}, {"euid": "2", **data}]))
        self.assertEqual(len(releases), 1)
        self.assertEqual(releases[0]["kind"], "press_release")
        self.assertEqual(releases[0]["related_doi"], "doi:10.1234/work")


if __name__ == "__main__":
    unittest.main()
