"""TDD: chat research mode enables grade loop (A6/J4 partial)."""

from unittest.mock import MagicMock, patch

from app.agents.grade_evidence import grade_evidence_node, route_after_grade
from app.agents.state import AgentState


class TestResearchModeGrade:
    @patch("app.agents.grade_evidence.get_settings")
    def test_grade_enabled_via_research_mode_flag(self, mock_settings):
        mock_settings.return_value = MagicMock(
            rag_grade_evidence_enabled=False,
            rag_grade_score_threshold=0.5,
            rag_max_retrieve_passes=2,
        )
        state: AgentState = {
            "research_mode": True,
            "retrieved_chunks": [{"id": "1", "score": 0.1, "payload": {}}],
            "retrieve_pass": 1,
        }
        result = grade_evidence_node(state)
        assert result["evidence_weak"] is True

    @patch("app.agents.grade_evidence.get_settings")
    def test_route_reretrieve_in_research_mode(self, mock_settings):
        mock_settings.return_value = MagicMock(
            rag_grade_evidence_enabled=False,
            rag_max_retrieve_passes=2,
        )
        state: AgentState = {
            "research_mode": True,
            "evidence_weak": True,
            "retrieve_pass": 1,
        }
        assert route_after_grade(state) == "retrieve"
