from datetime import date
from http.client import HTTPMessage
from io import BytesIO
from dataclasses import replace
import json
from math import fsum
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from science import pipeline as cli
from science.analysis import quality_report, rank_surges, snapshot_id, title_terms
from science.data import build_snapshot
from science.test_pipeline import END, FIRST, LATER, START, batch, record


def research_fixture():
    # Mirror the seven publication days, giving the stable topic a constant 1/2
    # share on every occupied date. The early and late signals swap proportion.
    return [
        record("arxiv", f"2601.{day:05d}{i}v1", f"2026-01-{day:02d}", title=title)
        for day in (1, 4, 7, 8, 11, 14)
        for i, title in enumerate(("Quasiparticle", "Quasiparticle",
                                   "CO₂ CO₂ Li-ion solid-state battery"
                                   if day >= 8 else "Graphene",
                                   "Phonon"))
    ]


class ScienceAnalysisTests(unittest.TestCase):
    def test_scientific_terms_retain_formulas_and_compounds(self):
        terms = title_terms("CO₂ and Li-ion; solid-state battery; Li ion")
        self.assertIn("co2", terms)
        self.assertIn("li-ion", terms)
        self.assertIn("solid-state battery", terms)
        self.assertNotIn("li-ion solid-state", terms)
        self.assertEqual(terms, title_terms("CO2 and Li‑ion; solid state battery"))

    def test_decay_against_independent_calculation_and_field_counts(self):
        rows = research_fixture()
        extra = record("openalex", "W3", "2026-01-14",
                       ("arxiv:" + rows[-2].source_id.removesuffix("v1"),))
        biomedical = record("europe_pmc", "MED:1", "2026-01-08", title="Graphene")
        biomedical = replace(biomedical, field="biomedicine")
        batches = [batch("arxiv", rows), batch("openalex", [extra]),
                   batch("europe_pmc", [biomedical])]
        snapshot = build_snapshot(batches, date.fromisoformat(END), FIRST)
        result = rank_surges(snapshot, top=30)
        field = result["fields"]["materials-science"]
        by_term = {row["term"]: row for row in field["candidates"]}
        late, stable, early = (by_term[term] for term in ("co2", "quasiparticle", "graphene"))
        days = (1, 4, 7, 8, 11, 14)
        for half_life, name in ((3, "short_share"), (7, "long_share")):
            expected = fsum(2 ** ((day - 14) / half_life) for day in (8, 11, 14)) / (
                4 * fsum(2 ** ((day - 14) / half_life) for day in days))
            self.assertAlmostEqual(late[name], expected)
        self.assertGreater(late["change_pp"], 0)
        self.assertEqual(stable["change_pp"], 0)
        self.assertLess(early["change_pp"], 0)
        self.assertEqual(late["recent"], {"mentions": 3, "total": 12})
        self.assertEqual(late["previous"], {"mentions": 0, "total": 12})
        self.assertEqual(len(late["evidence"]), 3)
        self.assertTrue(any(len(work["records"]) == 2 for work in late["evidence"]))
        self.assertEqual(result["fields"]["biomedicine"]["status"], "insufficient_sample")
        self.assertEqual(field["rankings"]["recent_count"][0], "quasiparticle")
        self.assertIn("co2", field["rankings"]["decayed_surge"])
        for other in ("quasiparticle", "graphene"):
            self.assertNotIn(other, field["rankings"]["decayed_surge"])
        self.assertEqual(result, rank_surges(build_snapshot(batches[::-1], date.fromisoformat(END),
                                                            FIRST), top=30))
        self.assertNotEqual(result, rank_surges(snapshot, short=2, long=6, top=30))

    def test_gap_zero_results_and_insufficient_sample_differ(self):
        day = date.fromisoformat(END)
        gap = batch("arxiv", [])
        gap["status"] = "incomplete"
        gap["error"] = "HTTP 429"
        empty = batch("europe_pmc", [], reported_total=0)
        few = batch("openalex", [record("openalex", "W1", "2026-01-08")])
        for batches, status in (([gap], "collection_gap"), ([gap, empty], "no_results"),
                                ([gap, few], "insufficient_sample")):
            self.assertEqual(rank_surges(build_snapshot(batches, day, FIRST))["status"], status)

    def test_quality_counts_before_and_after_merge_and_cutoff(self):
        arxiv = record("arxiv", "2601.01234v1", "2026-01-03")
        openalex = record("openalex", "W1", "2026-01-08", ("arxiv:2601.01234",))
        own = record("openalex", "W2", "2026-01-11")
        future = record("openalex", "W3", "2026-01-12")
        batches = [
            batch("arxiv", [arxiv], reported_total=1),
            batch("openalex", [openalex, own], reported_total=2),
            batch("openalex", [future], observed=LATER, reported_total=1),
        ]
        snapshot = build_snapshot(batches, date.fromisoformat(END), FIRST)
        report = quality_report(batches, snapshot)
        self.assertEqual(report["snapshot_id"], snapshot_id(snapshot))
        self.assertEqual(report["totals"], {"eligible_source_records": 3, "unique_works": 2})
        self.assertEqual(report["sources"]["openalex"]["day_precision"], {"count": 2, "rate": 1.0})
        self.assertEqual(report["openalex_exclusive_by_field"]["materials-science"], 1)
        self.assertEqual(report["cross_source_example"]["before"], 2)
        self.assertEqual(report["cross_source_example"]["after"], 1)
        self.assertEqual(len(report["sources"]["europe_pmc"]["missing_days"]), 14)

    def test_partial_exact_overlap_is_diagnostic_only(self):
        arxiv = record("arxiv", "2601.01234v1", "2026-01-03", ("doi:10.1234/shared",))
        other = record("openalex", "W1", "2026-01-08", ("doi:10.1234/shared",))
        batches = [batch("arxiv", [arxiv]), batch("openalex", [other])]
        for item in batches:
            item["status"] = "incomplete"
        snapshot = build_snapshot(batches, date.fromisoformat(END), FIRST)
        report = quality_report(batches, snapshot)
        self.assertEqual(report["totals"]["unique_works"], 0)
        self.assertIsNone(report["cross_source_example"])
        self.assertEqual(report["partial_exact_overlap_example"]["before"], 2)
        self.assertEqual(report["partial_exact_overlap_example"]["after"], 1)

    def test_openalex_header_retry_audit_and_no_key_in_manifest(self):
        headers = HTTPMessage()
        reply = HTTPError(cli.OPENALEX_URL, 429, "rate limit", headers, None)
        body = BytesIO(b'{"meta":{"count":0},"results":[]}')
        with patch.dict("os.environ", {"OPENALEX_API_KEY": "test-secret"}), \
             patch.object(cli, "urlopen", side_effect=[reply, body]) as open_url, \
             patch.object(cli.time, "sleep"):
            result = cli.collect("openalex", date.fromisoformat(START), date.fromisoformat(END), 2)
        request = open_url.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer test-secret")
        self.assertNotIn("test-secret", request.full_url)
        self.assertNotIn("test-secret", json.dumps(result))
        self.assertEqual(result["reported_total"], 0)
        self.assertEqual(result["pages"][0]["attempts"][0]["code"], 429)
        self.assertEqual(result["status"], "complete")

    def test_changed_provider_total_preserves_partial_evidence(self):
        responses = [
            {"hitCount": 2, "nextCursorMark": "next", "resultList": {
                "result": [{"source": "PPR", "id": "PPR1", "title": "Paper",
                            "firstPublicationDate": "2026-01-09"}]}},
            {"hitCount": 3, "nextCursorMark": "new", "resultList": {
                "result": [{"source": "PPR", "id": "PPR2", "title": "Another paper",
                            "firstPublicationDate": "2026-01-09"}]}},
        ]
        with patch.object(cli, "fetch", side_effect=[json.dumps(row).encode() for row in responses]):
            result = cli.collect("europe_pmc", date.fromisoformat(START), date.fromisoformat(END), 2)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["reported_total"], 2)
        self.assertEqual(result["normalized_count"], 2)
        self.assertEqual(result["pages"][-1]["reported_total"], 3)
        self.assertEqual(result["pages"][-1]["status"], "incomplete")

    def test_cli_emits_matching_snapshot_quality_and_rank_ids(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, snapshot = root / "batch.json", root / "snapshot.json"
            quality, rank = root / "quality.json", root / "surges.json"
            cli.write_new(source, batch("arxiv", research_fixture()))
            for arguments in (
                ["snapshot", "--end", END, "--as-of", FIRST, "--output", snapshot, source],
                ["quality", "--snapshot", snapshot, "--output", quality, source],
                ["rank", "--snapshot", snapshot, "--output", rank],
            ):
                subprocess.run([sys.executable, "-m", "science.pipeline", *map(str, arguments)],
                               check=True, capture_output=True)
            payloads = [json.loads(file.read_text()) for file in (snapshot, quality, rank)]
            self.assertEqual(len({payload["snapshot_id"] for payload in payloads}), 1)
            self.assertTrue(payloads[2]["fields"]["materials-science"]["rankings"]["decayed_surge"])


if __name__ == "__main__":
    unittest.main()
