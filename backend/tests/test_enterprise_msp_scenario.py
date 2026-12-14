"""Contract tests for the Apex MSP enterprise fixture pack.

These tests encode the end-user story: one L2 engineer, two customers
(tenants), three projects, prior-resolution recall, and isolation.
They do not call a live API or LLM.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.agents.mode_nodes import triage_node
from app.agents.synthesis import (
    INSUFFICIENT_EVIDENCE_RESPONSE,
    _build_citations_from_ids,
    _build_evidence_with_ids,
    synthesis_node,
)
from app.agents.verify import _build_verify_prompt
from app.config import get_settings
from app.ingestion.common import chunk_text
from scripts import e2e_enterprise_msp as msp


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "data" / "apex-msp-scenario"
MANIFEST_PATH = SCENARIO / "manifest.json"
EXPECTED_PATH = SCENARIO / "expected_queries.json"
SCRIPT_PATH = ROOT / "backend" / "scripts" / "e2e_enterprise_msp.py"
GITIGNORE = ROOT / ".gitignore"

# Distinctive tokens that must never leak across tenant/project boundaries.
PAYMENTS_TOKENS = ("HB-4412", "HB-9104", "HB-PMT-001", "MAX_CHANNELS", "PEND_ACK", "pacs.008")
IB_TOKENS = ("IB-3301", "REDIS_MAXMEMORY", "session-store")
HEALTH_TOKENS = ("MH-2201", "NotOnOrAfter", "clock-skew", "NHI-lookup")

REQUIRED_QUERY_IDS = {
    "q1-similar-p1",
    "q2-root-cause",
    "q3-fix-plan",
    "q4-code-evidence",
    "q5-ib-isolation",
    "q6-health-isolation",
    "q7-cross-tenant-forbid",
    "q8-recurrence",
}


def _manifest() -> dict:
    assert MANIFEST_PATH.is_file(), f"missing {MANIFEST_PATH.relative_to(ROOT)}"
    return json.loads(MANIFEST_PATH.read_text())


def _expected() -> dict:
    assert EXPECTED_PATH.is_file(), f"missing {EXPECTED_PATH.relative_to(ROOT)}"
    return json.loads(EXPECTED_PATH.read_text())


def _concat_files(rel_paths: list[str]) -> str:
    blob = []
    for rel in rel_paths:
        path = ROOT / rel
        assert path.is_file(), f"missing ingest file {rel}"
        blob.append(path.read_text())
    return "\n".join(blob)


class TestEnterpriseMspFixturePack:
    def test_manifest_models_msp_two_customers_three_projects(self):
        manifest = _manifest()
        assert manifest["scenario_id"] == "apex-msp-harbour-hb-9104"
        tenants = {t["key"]: t for t in manifest["tenants"]}
        assert set(tenants) == {"harbour-bank", "metro-health"}
        assert tenants["harbour-bank"]["name"] == "Harbour Bank"
        assert tenants["metro-health"]["name"] == "Metro Health"

        projects = {(p["tenant_key"], p["key"]): p for p in manifest["projects"]}
        assert ("harbour-bank", "payments-switch") in projects
        assert ("harbour-bank", "internet-banking") in projects
        assert ("metro-health", "patient-portal") in projects
        assert projects[("harbour-bank", "payments-switch")]["name"] == "ISO 20022 Payments Switch"
        assert projects[("harbour-bank", "internet-banking")]["name"] == "Internet Banking"
        assert projects[("metro-health", "patient-portal")]["name"] == "Patient Portal"

        assert manifest["user"]["email"] == "jordan.lee@apexmanaged.co.nz"
        assert len(manifest["user"]["password"]) >= 8

    def test_every_ingest_path_exists_and_is_scoped(self):
        manifest = _manifest()
        ingest = manifest["ingest"]
        assert len(ingest) >= 12
        kinds = {row["kind"] for row in ingest}
        assert {"document", "email", "source_code"} <= kinds

        for row in ingest:
            path = ROOT / row["path"]
            assert path.is_file(), f"missing {row['path']}"
            assert row["tenant_key"] in {"harbour-bank", "metro-health"}
            assert row["project_key"] in {"payments-switch", "internet-banking", "patient-portal"}
            if row["kind"] == "source_code":
                assert row["path"].endswith(".py") or row["path"].endswith(".zip")

    def test_payments_files_hold_prior_resolution_and_current_incident(self):
        manifest = _manifest()
        paths = [
            row["path"]
            for row in manifest["ingest"]
            if row["tenant_key"] == "harbour-bank" and row["project_key"] == "payments-switch"
        ]
        blob = _concat_files(paths)
        for token in ("HB-4412", "HB-9104", "HB-PMT-001", "MAX_CHANNELS=80", "AA 7.2.4", "CAB-8821"):
            assert token in blob, f"payments pack missing {token}"

    def test_project_poison_pills_do_not_cross_file_scopes(self):
        manifest = _manifest()
        by_scope: dict[tuple[str, str], str] = {}
        for row in manifest["ingest"]:
            key = (row["tenant_key"], row["project_key"])
            by_scope[key] = by_scope.get(key, "") + "\n" + (ROOT / row["path"]).read_text()

        payments = by_scope[("harbour-bank", "payments-switch")]
        ib = by_scope[("harbour-bank", "internet-banking")]
        health = by_scope[("metro-health", "patient-portal")]

        for token in IB_TOKENS + HEALTH_TOKENS:
            assert token not in payments, f"payments leaked {token}"
        for token in PAYMENTS_TOKENS + HEALTH_TOKENS:
            assert token not in ib, f"internet banking leaked {token}"
        for token in PAYMENTS_TOKENS + IB_TOKENS:
            assert token not in health, f"patient portal leaked {token}"

        assert "IB-3301" in ib
        assert "MH-2201" in health

    def test_expected_queries_cover_recall_and_isolation(self):
        expected = _expected()
        ids = {q["id"] for q in expected["queries"]}
        assert REQUIRED_QUERY_IDS <= ids

        by_id = {q["id"]: q for q in expected["queries"]}
        similar = by_id["q1-similar-p1"]
        assert similar["tenant_key"] == "harbour-bank"
        assert similar["project_key"] == "payments-switch"
        assert "HB-4412" in similar["expect_any_keywords"]
        assert "MH-2201" in similar["forbid_keywords"]
        assert "IB-3301" in similar["forbid_keywords"]

        health = by_id["q6-health-isolation"]
        assert health["tenant_key"] == "metro-health"
        assert "MH-2201" in health["expect_any_keywords"]
        assert "HB-4412" in health["forbid_keywords"]

        cross = by_id["q7-cross-tenant-forbid"]
        assert cross["tenant_key"] == "metro-health"
        assert "HB-9104" in cross["forbid_keywords"]
        assert "MAX_CHANNELS" in cross["forbid_keywords"]

    def test_gitignore_tracks_the_scenario_folder(self):
        text = GITIGNORE.read_text()
        assert "!data/apex-msp-scenario/" in text
        assert "!data/apex-msp-scenario/**" in text

    def test_seed_script_targets_daily_and_isolated_ports(self):
        assert SCRIPT_PATH.is_file()
        source = SCRIPT_PATH.read_text()
        assert "--base-url" in source
        assert "127.0.0.1:8000" in source
        assert "manifest.json" in source
        assert "user[\"email\"]" in source
        assert "forbid_keywords" in source


def _grade(case_id, answer, *sources):
    case = next(q for q in _expected()["queries"] if q["id"] == case_id)
    return msp.evaluate_query(case, {"ok": True, "answer": answer, "citations": list(sources)})


def test_require_actual_sources_and_answer_facts_independently():
    ticket = {"source_name": "HB-4412-resolved-mq-channels.md"}
    answer = "HB-4412 resolved MQ exhaustion with AA 7.2.4 and MAX_CHANNELS=80 under CAB-8821."
    assert _grade("q1-similar-p1", answer, ticket)["passed"]
    assert not _grade("q1-similar-p1", answer)["citation_pass"]
    assert not _grade("q1-similar-p1", answer, {"source_name": "other.md", "snippet": answer})["citation_pass"]
    assert not _grade("q1-similar-p1", "HB-4412", {**ticket, "snippet": answer})["keyword_pass"]
    assert not _grade("q1-similar-p1", answer, {**ticket, "snippet": "MH-2201"})["isolation_pass"]


def test_unrelated_question_requires_explicit_abstention():
    case_id = "q7-cross-tenant-forbid"
    assert _grade(case_id, INSUFFICIENT_EVIDENCE_RESPONSE)["passed"]
    assert not _grade(case_id, "Try a portal SAML fix.")["passed"]
    assert not _grade(case_id, INSUFFICIENT_EVIDENCE_RESPONSE, {"source_name": "portal.md"})["passed"]


def test_recurrence_needs_child_and_prior_evidence_and_missed_canary():
    child = {"source_name": "HB-9312-canary-not-run.md"}
    change = {"source_name": "CAB-8821-change-record.md"}
    answer = (
        "HB-9312 follows HB-9104 and HB-4412. The canary was never sent. "
        "Deploy 7.2.4 before MAX_CHANNELS=80. Run EOM-CANARY-4412. "
        "Keep pend_ack_depth at or below 25 for 30 minutes and zero duplicates before reopening."
    )
    assert _grade("q8-recurrence", answer, child, change)["passed"]
    assert not _grade("q8-recurrence", answer, child)["passed"]
    assert not _grade("q8-recurrence", answer.replace("never sent", "successful"), child, change)["passed"]


@pytest.mark.parametrize("end", [None, "", "Final finding"])
def test_msp_scores_only_completed_streams_and_checks_citation_scope(end):
    events = [
        {"type": "token", "payload": {"text": "draft"}},
        {"type": "citation", "payload": {"tenant_id": 3, "project_id": 9, "source_name": "other.md"}},
    ]
    if end is not None:
        events.append({"type": "done", "payload": {"answer": end}})
    client = Mock()
    client.post.return_value.status_code = 200
    client.post.return_value.text = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
    result = msp.chat_sse(client, "http://localhost", "test", 3, 8, "What fixed it?", "pipeline", None)
    assert result["ok"] is bool(end)
    if end:
        assert result["answer"] == end
        assert not msp.evaluate_query(_expected()["queries"][0], result)["isolation_pass"]


def test_failed_case_or_ingest_fails_the_run():
    assert msp.run_passed(18, 18, 8, 8)
    assert msp.run_passed(0, 0, 8, 8)
    assert not msp.run_passed(18, 18, 7, 8)
    assert not msp.run_passed(17, 18, 8, 8)
    assert not msp.run_passed(0, 0, 0, 0)


def test_only_completed_ingest_jobs_count_towards_the_gate():
    assert msp.ingest_completed({"status": 200, "body": {"status": "completed"}})
    for status in ("queued", "running", "timeout", "failed", "error", None):
        assert not msp.ingest_completed({"status": 200, "body": {"status": status}})


@pytest.mark.parametrize("case", [q for q in _expected()["queries"] if q["agent_mode"] == "triage"],
                         ids=lambda q: q["id"])
def test_symptom_based_recall_reaches_retrieval_before_clarification(case):
    state = triage_node({"agent_mode": "triage", "message": case["query"], "tenant_id": 1, "project_id": 2})
    assert not state["needs_clarification"]


def test_vague_recall_still_needs_clarification():
    state = triage_node({"agent_mode": "triage", "message": "Any similar incidents?", "tenant_id": 1})
    assert state["needs_clarification"]


@pytest.mark.parametrize(("ticket_path", "fix"), [
    ("harbour-bank/payments-switch/tickets/HB-4412-resolved-mq-channels.md", "MAX_CHANNELS=80"),
    ("harbour-bank/internet-banking/tickets/IB-3301-redis-session-eviction.md", "volatile-ttl"),
    ("metro-health/patient-portal/tickets/MH-2201-resolved-clock-skew.md", "SAML_CLOCK_SKEW_SECONDS=120"),
])
def test_previous_fix_reaches_synthesis_and_verification(ticket_path, fix):
    ticket = SCENARIO / ticket_path
    chunk = next(text for text in chunk_text(ticket.read_text()) if fix in text)
    evidence, lookup = _build_evidence_with_ids([{
        "id": "old", "payload": {"source_name": ticket.name, "source_type": "document", "chunk_text": chunk},
    }])
    assert fix in evidence[0]["snippet"]
    citations = _build_citations_from_ids(["old"], lookup, max_citations=1)
    assert fix in _build_verify_prompt("Restore the approved value.", citations)


def test_citations_cannot_name_evidence_cut_by_prompt_budget(monkeypatch):
    monkeypatch.setattr(get_settings(), "rag_max_prompt_chars", 1100)
    llm = Mock()
    llm.invoke.return_value.content = json.dumps({
        "answer": "Use the approved change.", "citation_ids": ["shown", "hidden"],
    })
    monkeypatch.setattr("app.agents.synthesis.get_chat_llm_for_request", lambda *a, **kw: llm)
    result = synthesis_node({
        "message": "Which change applies?", "tenant_id": 1,
        "retrieved_chunks": [
            {"id": name, "payload": {"source_name": name, "chunk_text": "x" * 260}}
            for name in ["shown", "hidden"]
        ],
    })
    assert [c["source_name"] for c in result["final_answer"]["citations"]] == ["shown"]


@pytest.mark.parametrize("response", [
    json.dumps({
        "answer": "There are no similar incidents in this workspace. However, try the portal fix.",
        "citation_ids": ["portal"], "has_sufficient_evidence": True,
    }),
    'There are no relevant incidents. Try increasing the time limit on the other system.\n'
    '___CITATIONS_JSON___\n{"citation_ids":["portal"]}',
    '{"answer": "An incomplete model envelope must never become cited guidance for an engineer.',
])
def test_no_match_or_malformed_envelope_cannot_recommend_unrelated_fix(monkeypatch, response):
    llm = Mock()
    llm.invoke.return_value.content = response
    monkeypatch.setattr("app.agents.synthesis.get_chat_llm_for_request", lambda *a, **kw: llm)
    result = synthesis_node({
        "message": "What similar incidents explain payment timeouts?", "tenant_id": 2, "project_id": 3,
        "retrieved_chunks": [{"id": "portal", "payload": {
            "source_name": "portal.md", "chunk_text": "Restore time synchronisation on the portal.",
        }}],
    })
    assert result["final_answer"]["answer"] == INSUFFICIENT_EVIDENCE_RESPONSE
    assert not result["final_answer"]["citations"]
