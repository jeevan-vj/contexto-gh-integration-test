"""TDD: bounded grade_evidence → re-retrieve (A2)."""

from unittest.mock import MagicMock, patch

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
