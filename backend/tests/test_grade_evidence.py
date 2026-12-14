"""TDD: bounded grade_evidence → re-retrieve (A2)."""

from unittest.mock import MagicMock, patch

import pytest

from app.agents.grade_evidence import (
    _is_weak_evidence,
    grade_evidence_node,
    route_after_grade,
)
from app.agents.state import AgentState


class TestIsWeakEvidence:
    def test_empty_is_weak(self):
        settings = MagicMock()
        settings.rag_grade_score_threshold = 0.4
        assert _is_weak_evidence([], settings) is True

    def test_low_top_score_is_weak(self):
        settings = MagicMock()
        settings.rag_grade_score_threshold = 0.5
        chunks = [{"id": "1", "score": 0.3, "payload": {}}]
        assert _is_weak_evidence(chunks, settings) is True

    def test_strong_top_score_passes(self):
        settings = MagicMock()
        settings.rag_grade_score_threshold = 0.35
        chunks = [{"id": "1", "score": 0.8, "rerank_score": 0.9, "payload": {}}]
        assert _is_weak_evidence(chunks, settings) is False

    def test_uses_rerank_score_when_present(self):
        settings = MagicMock()
        settings.rag_grade_score_threshold = 0.5
        chunks = [{"id": "1", "score": 0.9, "rerank_score": 0.2, "payload": {}}]
        assert _is_weak_evidence(chunks, settings) is True


class TestGradeEvidenceNode:
    @pytest.mark.parametrize(("response", "abstain"), [
        ('{"sufficient": true, "matching_id": "one", "match_phrase": "worker queue"}', False),
        ('{"sufficient": true, "matching_id": "one"}', True),
        ('{"sufficient": true, "matching_id": "one", "match_phrase": "queue timeouts"}', True),
        ('{"sufficient": true, "matching_id": "one", "match_phrase": "queue stalled"}', True),
        ('{"sufficient": true, "matching_id": "one", "match_phrase": "queue"}', True),
        ('{"sufficient": false, "matching_id": null}', True),
        ('{"sufficient": true, "matching_id": "unknown", "match_phrase": "worker queue"}', True),
        ('{"sufficient": "false", "matching_id": "one", "match_phrase": "worker queue"}', True),
        ("invalid response", True),
        (None, True),
    ])
    @patch("app.agents.grade_evidence.get_chat_llm_for_request")
    def test_scoped_comparison_needs_a_matching_local_incident(self, get_llm, response, abstain):
        llm = get_llm.return_value
        if response is None:
            llm.invoke.side_effect = TimeoutError()
        else:
            llm.invoke.return_value.content = response
        state = grade_evidence_node({
            "message": "Another customer hit worker queue timeouts. Any similar incidents here?",
            "tenant_id": 1, "project_id": 2, "agent_mode": "pipeline",
            "retrieved_chunks": [{"id": "one", "score": 0.8, "payload": {"chunk_text": "Worker queue stalled."}}],
        })
        assert state["insufficient_evidence"] is abstain
        assert route_after_grade(state) == "synthesis"
        assert llm.invoke.call_count == 1

    @patch("app.agents.grade_evidence.get_chat_llm_for_request")
    def test_normal_lookup_does_not_add_a_comparison_call(self, get_llm):
        grade_evidence_node({"message": "Which similar incidents involved a worker queue timeout?", "tenant_id": 1})
        get_llm.assert_not_called()

    @pytest.mark.parametrize("override", [
        {"scope_mode": "all_authorized"}, {"attachments": [{"filename": "notes.md"}]},
        {"web_search_requested": True},
    ])
    @patch("app.agents.grade_evidence.get_chat_llm_for_request")
    def test_comparison_preserves_other_evidence_paths(self, get_llm, override):
        grade_evidence_node({
            "message": "Another account has similar problems.", "tenant_id": 1,
            "retrieved_chunks": [{"id": "one", "payload": {"chunk_text": "Worker queue stalled."}}],
            **override,
        })
        get_llm.assert_not_called()

    @patch("app.agents.grade_evidence.get_settings")
    def test_marks_weak_evidence(self, mock_settings):
        mock_settings.return_value = MagicMock(
            rag_grade_evidence_enabled=True,
            rag_llm_grade_enabled=False,
            rag_grade_score_threshold=0.5,
            rag_max_retrieve_passes=2,
        )
        state: AgentState = {
            "retrieved_chunks": [{"id": "1", "score": 0.2, "payload": {}}],
            "retrieve_pass": 1,
        }
        result = grade_evidence_node(state)
        assert result["evidence_weak"] is True

    @patch("app.agents.grade_evidence.get_settings")
    def test_marks_strong_evidence(self, mock_settings):
        mock_settings.return_value = MagicMock(
            rag_grade_evidence_enabled=True,
            rag_llm_grade_enabled=False,
            rag_grade_score_threshold=0.35,
            rag_max_retrieve_passes=2,
        )
        state: AgentState = {
            "retrieved_chunks": [{"id": "1", "score": 0.9, "payload": {}}],
            "retrieve_pass": 1,
        }
        result = grade_evidence_node(state)
        assert result["evidence_weak"] is False

    @patch("app.agents.grade_evidence.get_chat_llm_for_request")
    @patch("app.agents.grade_evidence.get_settings")
    def test_llm_grade_sets_rewritten_query(self, mock_settings, mock_get_chat_llm):
        mock_settings.return_value = MagicMock(
            rag_grade_evidence_enabled=True,
            rag_llm_grade_enabled=True,
            rag_grade_score_threshold=0.35,
            rag_max_retrieve_passes=2,
        )
        llm = MagicMock()
        mock_get_chat_llm.return_value = llm
        llm.invoke.return_value = MagicMock(
            content='{"sufficient": false, "missing_info": ["Refund policy exact days"], "rewritten_query": "refund policy exact days from KB"}'
        )
        state: AgentState = {
            "message": "what is refund policy?",
            "model_id": None,
            "retrieved_chunks": [{"id": "1", "score": 0.9, "payload": {"chunk_text": "Policy excerpt"}}],
            "retrieve_pass": 1,
        }

        result = grade_evidence_node(state)

        assert result["evidence_weak"] is True
        assert result["force_query_expansion"] is True
        assert result["rewritten_query"] == "refund policy exact days from KB"
        assert result["grade_result"]["sufficient"] is False


class TestRouteAfterGrade:
    @patch("app.agents.grade_evidence.get_settings")
    def test_reretrieve_when_weak_and_under_max_passes(self, mock_settings):
        mock_settings.return_value = MagicMock(
            rag_grade_evidence_enabled=True,
            rag_llm_grade_enabled=False,
            rag_max_retrieve_passes=2,
        )
        state: AgentState = {"evidence_weak": True, "retrieve_pass": 1}
        assert route_after_grade(state) == "retrieve"

    @patch("app.agents.grade_evidence.get_settings")
    def test_synthesis_when_strong(self, mock_settings):
        mock_settings.return_value = MagicMock(
            rag_grade_evidence_enabled=True,
            rag_llm_grade_enabled=False,
            rag_max_retrieve_passes=2,
        )
        state: AgentState = {"evidence_weak": False, "retrieve_pass": 1}
        assert route_after_grade(state) == "synthesis"

    @patch("app.agents.grade_evidence.get_settings")
    def test_synthesis_after_max_passes_even_if_weak(self, mock_settings):
        mock_settings.return_value = MagicMock(
            rag_grade_evidence_enabled=True,
            rag_llm_grade_enabled=False,
            rag_max_retrieve_passes=2,
        )
        state: AgentState = {"evidence_weak": True, "retrieve_pass": 2}
        assert route_after_grade(state) == "synthesis"

    @patch("app.agents.grade_evidence.get_settings")
    def test_reretrieve_when_llm_grade_marks_insufficient(self, mock_settings):
        mock_settings.return_value = MagicMock(
            rag_grade_evidence_enabled=True,
            rag_llm_grade_enabled=True,
            rag_max_retrieve_passes=2,
        )
        state: AgentState = {
            "evidence_weak": False,
            "retrieve_pass": 1,
            "grade_result": {"sufficient": False},
        }
        assert route_after_grade(state) == "retrieve"

    def test_end_on_error(self):
        state: AgentState = {"error_node": "grade", "evidence_weak": True, "retrieve_pass": 1}
        assert route_after_grade(state) == "end_on_error"
