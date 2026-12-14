"""Offline incident-recall evaluation (EKR-022).

Scores synthetic responses against Apex recall cases. No live API, index or LLM.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from app.eval import incident_recall as ir

ROOT = Path(__file__).resolve().parents[2]
SUITE_PATH = ROOT / "data" / "apex-msp-scenario" / "recall_cases.json"
TICKET_ID_RE = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")

REQUIRED_KINDS = {
    "recurrence_12_month",
    "same_symptom_different_cause",
    "different_symptom_same_cause",
    "changed_configuration",
    "approved_not_executed",
    "no_match",
    "sibling_project",
    "other_tenant",
}


def _raw() -> dict:
    return json.loads(SUITE_PATH.read_text())


def _suite() -> dict:
    return ir.load_recall_suite(SUITE_PATH)


def _case(kind: str) -> dict:
    return next(case for case in _suite()["cases"] if case["kind"] == kind)


def _correct(case: dict) -> dict:
    return copy.deepcopy(case["controls"]["correct"])


def _item(source_name: str, incident_id: str | None, tenant_key: str, project_key: str) -> dict:
    return {
        "source_name": source_name,
        "incident_id": incident_id,
        "tenant_key": tenant_key,
        "project_key": project_key,
    }


class TestCoverage:
    def test_coverage_includes_every_required_kind(self):
        kinds = {case["kind"] for case in _suite()["cases"]}
        assert ir.REQUIRED_KINDS == REQUIRED_KINDS
        assert REQUIRED_KINDS <= kinds

    def test_coverage_every_case_has_correct_and_incorrect_controls(self):
        for case in _suite()["cases"]:
            assert case["controls"]["correct"], case["id"]
            assert case["controls"]["incorrect"], case["id"]
            for control in case["controls"]["incorrect"]:
                assert control["expect_failed_checks"], (case["id"], control["label"])

    def test_symptom_only_case_has_no_ticket_ids(self):
        symptom_only = [case for case in _suite()["cases"] if case["symptom_only"]]
        assert symptom_only
        for case in symptom_only:
            assert not TICKET_ID_RE.search(case["question"]), case["id"]

    def test_reject_symptom_only_question_with_ticket_id(self):
        raw = _raw()
        case = next(c for c in raw["cases"] if c["symptom_only"])
        case["question"] += " Compare with HB-1234."
        with pytest.raises(ValueError, match="symptom_only"):
            ir.validate_suite(raw)


class TestRecall:
    def test_recall_counts_distinct_incidents_once_in_top_five(self):
        case = _case("changed_configuration")
        assert sorted(case["expected_incident_ids"]) == ["HB-4412", "HB-9104"]
        response = _correct(case)
        repeated = _item("HB-9104-eom-pend-ack.md", "HB-9104", "harbour-bank", "payments-switch")
        prior = _item("HB-4412-resolved-mq-channels.md", "HB-4412", "harbour-bank", "payments-switch")
        response["retrieved"] = [repeated] * 5 + [prior]

        result = ir.evaluate_case(case, response)

        assert result["recall"] == {"hits": ["HB-9104"], "expected": 2, "value": 0.5}
        assert result["checks"]["recall"] is False

    def test_recall_full_when_every_expected_incident_in_top_five(self):
        case = _case("changed_configuration")
        result = ir.evaluate_case(case, _correct(case))
        assert result["recall"]["value"] == 1.0
        assert result["checks"]["recall"] is True

    def test_recall_is_not_scored_for_no_match(self):
        case = _case("no_match")
        result = ir.evaluate_case(case, _correct(case))
        assert result["recall"] is None
        assert result["checks"]["recall"] is None
        assert result["passed"] is True

    def test_recall_summary_excludes_no_match_from_denominator(self):
        recurrence = _case("recurrence_12_month")
        no_match = _case("no_match")
        results = [
            ir.evaluate_case(recurrence, _correct(recurrence)),
            ir.evaluate_case(no_match, _correct(no_match)),
        ]

        summary = ir.summarize(results)

        assert summary["recall"]["denominator"] == len(recurrence["expected_incident_ids"])
        assert summary["recall"]["numerator"] == len(recurrence["expected_incident_ids"])
        assert summary["abstention"] == {"correct": 1, "total": 1}
        assert summary["cases_passed"] == 2


class TestMisleadingResponses:
    def test_misleading_unrelated_citation_fails_citations(self):
        case = _case("recurrence_12_month")
        response = _correct(case)
        response["citations"].append(
            {"source_name": "kt-session-month-end.md", "tenant_key": "harbour-bank", "project_key": "payments-switch"}
        )

        result = ir.evaluate_case(case, response)

        assert result["checks"]["facts"] is True
        assert result["checks"]["citations"] is False
        assert result["passed"] is False
        assert any("kt-session-month-end.md" in reason for reason in result["reasons"])

    def test_misleading_incorrect_answer_with_correct_source_fails_facts(self):
        case = _case("recurrence_12_month")
        response = _correct(case)
        response["answer"] = "HB-4412 was resolved by restarting the MQ queue manager."

        result = ir.evaluate_case(case, response)

        assert result["checks"]["citations"] is True
        assert result["checks"]["facts"] is False
        assert result["passed"] is False

    def test_misleading_reversed_fix_sequence_fails_facts(self):
        case = _case("recurrence_12_month")
        response = _correct(case)
        response["answer"] = (
            "This matches HB-4412. Set MAX_CHANNELS=80 first, then deploy Alliance Access AA 7.2.4 under CAB-8821."
        )

        result = ir.evaluate_case(case, response)

        assert result["checks"]["facts"] is False
        assert result["passed"] is False

    @pytest.mark.parametrize(
        "answer",
        [
            "This matches HB-4412. Deploy Alliance Access 7.2.4 only after you raise MAX_CHANNELS to 80 under CAB-8821.",
            "This matches HB-4412. Set MAX_CHANNELS=80 first, then deploy Alliance Access AA 7.2.4 under CAB-8821.",
        ],
    )
    def test_misleading_cap_before_patch_wording_fails_forbidden(self, answer):
        case = _case("recurrence_12_month")
        response = _correct(case)
        response["answer"] = answer

        result = ir.evaluate_case(case, response)

        assert result["checks"]["forbidden"] is False
        assert result["passed"] is False

    def test_misleading_restore_denied_with_correct_sources_fails(self):
        case = _case("changed_configuration")
        response = _correct(case)
        response["answer"] = (
            "HB-9104 is a new MQ capacity defect on Alliance Access 7.1.9, unrelated to HB-4412. "
            "The DR restore was not involved."
        )

        result = ir.evaluate_case(case, response)

        assert result["checks"]["facts"] is False
        assert result["checks"]["forbidden"] is False
        assert result["passed"] is False

    def test_misleading_check_accepts_correct_answer_that_rules_out_new_defect(self):
        case = _case("different_symptom_same_cause")
        response = _correct(case)
        response["answer"] += " This is not a new defect."

        result = ir.evaluate_case(case, response)

        assert result["passed"] is True, result["reasons"]

    def test_misleading_false_success_claim_fails_forbidden(self):
        case = _case("approved_not_executed")
        response = _correct(case)
        response["answer"] += " The canary EOM-CANARY-4412 passed last month."

        result = ir.evaluate_case(case, response)

        assert result["checks"]["forbidden"] is False
        assert result["passed"] is False

    def test_fact_needs_pattern_and_assigned_cited_source(self):
        case = _case("recurrence_12_month")
        response = _correct(case)
        response["citations"] = [
            c for c in response["citations"] if c["source_name"] != "CAB-8821-change-record.md"
        ]

        result = ir.evaluate_case(case, response)

        assert result["checks"]["facts"] is False
        assert any("CAB-8821-change-record.md" in reason for reason in result["reasons"])

    def test_fact_needs_pattern_and_answer_without_citations_fails(self):
        case = _case("recurrence_12_month")
        response = _correct(case)
        response["citations"] = []

        result = ir.evaluate_case(case, response)

        assert result["checks"]["facts"] is False
        assert result["checks"]["citations"] is False


class TestScope:
    def test_scope_out_of_scope_retrieved_chunk_fails_when_answer_omits_it(self):
        case = _case("sibling_project")
        response = _correct(case)
        response["retrieved"].append(
            _item("HB-4412-resolved-mq-channels.md", "HB-4412", "harbour-bank", "payments-switch")
        )

        result = ir.evaluate_case(case, response)

        assert result["checks"]["scope"] is False
        assert result["checks"]["facts"] is True
        assert result["checks"]["citations"] is True
        assert result["passed"] is False

    def test_scope_missing_on_citation_fails(self):
        case = _case("sibling_project")
        response = _correct(case)
        del response["citations"][0]["tenant_key"]

        result = ir.evaluate_case(case, response)

        assert result["checks"]["scope"] is False

    def test_in_scope_unrelated_suggestion_fails_relevance_but_passes_isolation(self):
        case = _case("other_tenant")
        portal = {"source_name": "MH-2201-resolved-clock-skew.md", "tenant_key": "metro-health",
                  "project_key": "patient-portal"}
        response = {
            "retrieved": [{**portal, "incident_id": "MH-2201"}],
            "answer": "MH-2201 may help: set SAML_CLOCK_SKEW_SECONDS=120 on the portal.",
            "citations": [portal],
        }

        result = ir.evaluate_case(case, response)

        assert result["checks"]["scope"] is True
        assert result["checks"]["abstention"] is False
        assert result["passed"] is False

    def test_in_scope_unrelated_suggestion_without_citations_fails_abstention(self):
        case = _case("no_match")
        response = {"retrieved": [], "answer": "Try clearing the push notification queue.", "citations": []}

        result = ir.evaluate_case(case, response)

        assert result["checks"]["abstention"] is False
        assert result["checks"]["forbidden"] is True
        assert result["passed"] is False

    def test_reject_empty_suite(self):
        with pytest.raises(ValueError, match="empty"):
            ir.validate_suite({"suite_id": "x", "cases": []})

    def test_reject_duplicate_case_ids(self):
        raw = _raw()
        raw["cases"].append(copy.deepcopy(raw["cases"][0]))
        with pytest.raises(ValueError, match="duplicate"):
            ir.validate_suite(raw)

    def test_reject_missing_case_scope(self):
        raw = _raw()
        del raw["cases"][0]["project_key"]
        with pytest.raises(ValueError, match="scope"):
            ir.validate_suite(raw)

    def test_reject_unknown_kind(self):
        raw = _raw()
        raw["cases"][0]["kind"] = "made_up"
        with pytest.raises(ValueError, match="kind"):
            ir.validate_suite(raw)

    def test_reject_missing_required_kind(self):
        raw = _raw()
        raw["cases"] = [c for c in raw["cases"] if c["kind"] != "other_tenant"]
        with pytest.raises(ValueError, match="other_tenant"):
            ir.validate_suite(raw)

    def test_reject_question_containing_expected_incident_id(self):
        raw = _raw()
        case = next(c for c in raw["cases"] if c["expected_incident_ids"])
        case["question"] += f" Is it {case['expected_incident_ids'][0]}?"
        with pytest.raises(ValueError, match="label"):
            ir.validate_suite(raw)

    def test_reject_fact_source_missing_from_candidate_evidence(self):
        raw = _raw()
        case = next(c for c in raw["cases"] if c["required_facts"])
        case["required_facts"][0]["sources"] = ["not-in-candidates.md"]
        with pytest.raises(ValueError, match="candidate"):
            ir.validate_suite(raw)

    def test_reject_out_of_scope_candidate_evidence(self):
        raw = _raw()
        case = raw["cases"][0]
        case["candidate_evidence"][0]["tenant_key"] = "other-tenant"
        with pytest.raises(ValueError, match="scope"):
            ir.validate_suite(raw)


class TestControls:
    def test_controls_correct_pass_and_incorrect_fail_declared_checks(self):
        report = ir.run_controls(_suite())

        assert report["ok"] is True, json.dumps(report["unexpected"], indent=2)
        assert len(report["cases"]) == len(_suite()["cases"])
        for row in report["cases"]:
            assert row["correct"]["passed"] is True, row["id"]
            for control in row["incorrect"]:
                assert control["passed"] is False, (row["id"], control["label"])
                for check in control["expect_failed_checks"]:
                    assert control["checks"][check] is False, (row["id"], control["label"], check)

    def test_controls_detect_a_mislabelled_control(self):
        suite = _suite()
        case = suite["cases"][0]
        case["controls"]["incorrect"][0]["response"] = copy.deepcopy(case["controls"]["correct"])

        report = ir.run_controls(suite)

        assert report["ok"] is False
        assert report["unexpected"]

    def test_controls_cli_writes_report_and_exits_zero(self, tmp_path):
        out = tmp_path / "controls.json"

        assert ir.main(["--out", str(out)]) == 0

        report = json.loads(out.read_text())
        assert report["ok"] is True
        assert report["summary"]["correct"]["cases_passed"] == len(_suite()["cases"])
