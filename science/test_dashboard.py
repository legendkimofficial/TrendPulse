import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from science.dashboard import create_app
from science.collector import missing_ranges
from datetime import date
from science.demo import demo_snapshot
from science.evaluate import DEMO_CASES, evaluate
from science.solar import ScienceView, assess

FIELD = "materials-science"
TERM = "solid-state battery"


def tool_message(term=TERM):
    return {"choices": [{"message": {"tool_calls": [
        {"id": str(index), "type": "function", "function": {
            "name": name, "arguments": json.dumps(args)}}
        for index, (name, args) in enumerate((
            ("list_candidates", {}), ("get_candidate_stats", {"term": term}),
            ("search_evidence", {"term": term}),
        ))
    ]}}]}


def final_message(term, work_id, verdict="hot_topic"):
    return {"choices": [{"message": {"content": json.dumps({
        "label": term, "terms": [term], "verdict": verdict,
        "rationale": "최근 자료에서 관측된 상승입니다.", "citation_ids": [work_id],
    })}}]}


class ScienceDashboardTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = demo_snapshot()
        self.view = ScienceView(self.snapshot, demo=True)

    def test_mock_solar_calls_read_only_tools_then_cites(self):
        work = self.view.evidence(FIELD, TERM)[0]["work_id"]
        with patch.dict(os.environ, {"UPSTAGE_API_KEY": "stub"}):
            with patch("science.solar._post", side_effect=[tool_message(),
                                                           final_message(TERM, work)]) as request:
                result = assess(self.view, FIELD, TERM)
        self.assertEqual(result["mode"], "solar")
        self.assertEqual(result["verdict"], "hot_topic")
        self.assertEqual(result["citations"][0]["work_id"], work)
        self.assertEqual(result["snapshot_id"], self.view.snapshot["snapshot_id"])
        self.assertEqual(request.call_args_list[0].args[2]["tool_choice"], "required")
        messages = request.call_args_list[1].args[2]["messages"]
        payload = json.loads(next(msg["content"] for msg in messages
                                  if msg.get("tool_call_id") == "1"))
        self.assertEqual(payload["snapshot_id"], result["snapshot_id"])

    def test_rejects_invented_citations_and_delegates_to_offline(self):
        bogus = final_message(TERM, "record:missing")
        with patch.dict(os.environ, {"UPSTAGE_API_KEY": "stub"}), patch(
            "science.solar._post", side_effect=[tool_message(), bogus, bogus]
        ):
            result = assess(self.view, FIELD, TERM)
        self.assertEqual(result["mode"], "offline_fallback")
        self.assertEqual(result["warning"], "solar_validation_failed")
        self.assertNotIn("record:missing", {row["work_id"] for row in result["citations"]})

    def test_solar_can_group_terms_with_shared_cited_research(self):
        other = "solid-state"
        work_id = self.view.evidence(FIELD, TERM)[0]["work_id"]
        selected = tool_message()["choices"][0]["message"]["tool_calls"]
        related = tool_message(other)["choices"][0]["message"]["tool_calls"][1:]
        for index, call in enumerate(related, start=len(selected)):
            call["id"] = str(index)
        messages = [{"choices": [{"message": {"tool_calls": selected + related}}]},
                    {"choices": [{"message": {"content": json.dumps({
                        "label": "고체전지", "terms": [TERM, other], "verdict": "hot_topic",
                        "rationale": "동일한 연구에서 확인된 표현입니다.",
                        "citation_ids": [work_id],
                    })}}]}]
        with patch.dict(os.environ, {"UPSTAGE_API_KEY": "stub"}), patch(
            "science.solar._post", side_effect=messages
        ):
            result = assess(self.view, FIELD, TERM)
        self.assertEqual((result["mode"], result["terms"]), ("solar", [TERM, other]))

    def test_field_comparison_can_select_a_different_candidate(self):
        terms = ("battery", "isotope", "lattice")
        selected = terms[-1]
        calls = [{"id": "list", "type": "function", "function": {
            "name": "list_candidates", "arguments": "{}"}}]
        for term in terms:
            for call in tool_message(term)["choices"][0]["message"]["tool_calls"][1:]:
                calls.append({**call, "id": str(len(calls))})
        work = self.view.evidence(FIELD, selected)[0]["work_id"]
        with patch("science.solar._post", side_effect=[
            {"choices": [{"message": {"tool_calls": calls}}]},
            final_message(selected, work, verdict="watch"),
        ]):
            with create_app(self.snapshot, demo=True).test_client() as client:
                client.post("/api/science/solar-key", json={"key": "stub"})
                result = client.post("/api/science/assess", json={
                    "snapshot_id": self.view.snapshot["snapshot_id"],
                    "field": FIELD, "mode": "compare_field",
                }).get_json()
        self.assertEqual(result["mode"], "solar")
        self.assertEqual(result["stats"]["term"], selected)
        self.assertEqual([x["term"] for x in result["compared_terms"]], list(terms))
        self.assertEqual(result["citations"][0]["work_id"], work)

    def test_field_comparison_rejects_unread_candidates(self):
        from science.solar import compare_field
        work = self.view.evidence(FIELD, "battery")[0]["work_id"]
        answer = final_message("battery", work)
        with patch("science.solar._post", side_effect=[tool_message("battery"), answer, answer]):
            result = compare_field(self.view, FIELD, api_key="stub")
        self.assertEqual(result["mode"], "offline_fallback")
        self.assertEqual(result["warning"], "solar_validation_failed")

    def test_upstage_failure_returns_source_grounded_offline_result(self):
        response = HTTPError("https://api.upstage.ai", 401, "Invalid key", None, None)
        with patch.dict(os.environ, {"UPSTAGE_API_KEY": "stub"}), patch(
            "science.solar._post", side_effect=response
        ):
            result = assess(self.view, FIELD, TERM)
        self.assertEqual(result["warning"], "solar_api_error")
        self.assertTrue(result["citations"])

    def test_web_routes_reject_stale_snapshots_and_use_offline_without_key(self):
        with patch.dict(os.environ, {"UPSTAGE_API_KEY": ""}):
            with create_app(self.snapshot, demo=True).test_client() as client:
                data = client.get("/api/science").get_json()
                self.assertTrue(data["demo"])
                self.assertIn(FIELD, data["fields"])
                args = {"field": FIELD, "term": TERM}
                detail = client.get("/api/science/topic", query_string=args).get_json()
                self.assertEqual(sum(row["mentions"] for row in detail["daily"].values()), 7)
                args["snapshot_id"] = "stale"
                self.assertEqual(client.post("/api/science/assess", json=args).status_code, 409)
                args["snapshot_id"] = data["snapshot_id"]
                result = client.post("/api/science/assess", json=args).get_json()
                self.assertEqual(result["mode"], "offline")
                self.assertEqual(result["stats"]["change_pp"], detail["stats"]["change_pp"])
                with client.get("/static/dashboard.js") as asset:
                    self.assertEqual(asset.status_code, 200)

    def test_dashboard_key_stays_in_one_app_instance(self):
        work = self.view.evidence(FIELD, TERM)[0]["work_id"]
        from unittest.mock import Mock
        transport = Mock(side_effect=[tool_message(), final_message(TERM, work)])
        app = create_app(self.snapshot, demo=True, transport=transport)
        args = {"field": FIELD, "term": TERM, "snapshot_id": self.view.snapshot["snapshot_id"]}
        with app.test_client() as client:
            rejected = client.post("/api/science/solar-key", json={"key": "stub"},
                                   headers={"Origin": "https://example.org"})
            self.assertEqual(rejected.status_code, 403)
            result = client.post("/api/science/solar-key", json={"key": "stub"})
            self.assertEqual(result.get_json(), {"solar_configured": True})
            self.assertEqual(result.headers["Cache-Control"], "no-store")
            self.assertEqual(client.post("/api/science/assess", json=args).get_json()["mode"], "solar")
            self.assertEqual(transport.call_args.args[1], "stub")
            self.assertTrue(client.get("/api/science").get_json()["solar_configured"])
            client.post("/api/science/solar-key", json={"key": ""})
            self.assertEqual(client.post("/api/science/assess", json=args).get_json()["mode"], "offline")
        with create_app(self.snapshot, demo=True).test_client() as client:
            self.assertFalse(client.get("/api/science").get_json()["solar_configured"])

    def test_separate_collector_output_is_discovered_after_publication(self):
        with TemporaryDirectory() as root:
            directory = Path(root) / "run-20260115"
            directory.mkdir()
            as_of = "2026-01-16T00:00:00+00:00"
            (directory / "snapshot.json").write_text(json.dumps({**self.snapshot, "as_of": as_of}))
            with create_app(self.snapshot, latest_dir=Path(root)).test_client() as client:
                initial = client.get("/api/science").get_json()
                self.assertNotEqual(initial["as_of"], as_of)
                (directory / "surges.json").write_text("{}")
                self.assertEqual(client.get("/api/science").get_json()["as_of"], as_of)
                stale = client.get("/api/science/topic", query_string={
                    "snapshot_id": initial["snapshot_id"], "field": FIELD, "term": TERM})
                self.assertEqual(stale.status_code, 409)

    def test_missing_ranges_skip_completed_days(self):
        days = list(missing_ranges(date(2026, 12, 7), date(2026, 12, 12),
                                   [{"start": "2026-12-07", "end": "2026-12-08"},
                                    {"start": "2026-12-10", "end": "2026-12-10"}], 2))
        self.assertEqual([(str(start), str(end)) for start, end in days],
                         [("2026-12-09", "2026-12-09"), ("2026-12-11", "2026-12-12")])

    def test_dashboard_keeps_eligible_run_when_latest_has_a_gap(self):
        with TemporaryDirectory() as root:
            root = Path(root)
            ready, failed = root / "run-01", root / "run-02"
            ready.mkdir()
            failed.mkdir()
            (ready / "snapshot.json").write_text(json.dumps(self.snapshot), encoding="utf-8")
            (failed / "snapshot.json").write_text(json.dumps({
                **self.snapshot, "as_of": "2026-01-16T00:00:00+00:00",
                "status": "collection_gap", "works": [], "active_sources": [],
            }), encoding="utf-8")
            for directory in (ready, failed):
                (directory / "surges.json").write_text("{}", encoding="utf-8")
            with create_app(self.snapshot, latest_dir=root).test_client() as client:
                data = client.get("/api/science").get_json()
            self.assertTrue(data["fields"])
            self.assertEqual(data["latest_collection"]["status"], "collection_gap")
            self.assertNotEqual(data["snapshot_id"], data["latest_collection"]["snapshot_id"])

    def test_gapped_snapshot_has_no_candidates(self):
        with create_app({**self.snapshot, "status": "collection_gap", "works": [],
                         "active_sources": []}).test_client() as client:
            result = client.get("/api/science").get_json()
            self.assertEqual(result["status"], "collection_gap")
            self.assertFalse(result["fields"])

    def test_evaluation_separates_candidate_miss_from_model_result(self):
        cases = [*DEMO_CASES, {"field": FIELD, "term": "unlisted", "expected": "hot_topic"}]
        with patch.dict(os.environ, {"UPSTAGE_API_KEY": ""}):
            report = evaluate(self.view, cases)
        self.assertEqual(report["counts"]["offline"], 4)
        self.assertEqual(report["counts"]["candidate_missing"], 1)
        self.assertTrue(all(case["matched"] for case in report["cases"][:-1]))
        self.assertNotIn("solar", report["counts"])


if __name__ == "__main__":
    unittest.main()
