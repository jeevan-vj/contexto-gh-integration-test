"""TDD: query planner for research mode (A3)."""

from unittest.mock import MagicMock, patch

from app.agents.planner import decompose_queries, planner_node, route_after_planner
from app.agents.state import AgentState


class TestDecomposeQueries:
    def test_returns_original_when_disabled(self):
        assert decompose_queries("payment errors", enabled=False) == ["payment errors"]

    def test_splits_llm_output(self):
        with patch("app.agents.planner.get_chat_llm_for_request") as mock_llm_factory:
            mock_llm = MagicMock()
            mock_llm_factory.return_value = mock_llm
            mock_llm.invoke.return_value = MagicMock(
                content="payment gateway timeout\nrefund policy\n"
            )
            result = decompose_queries("How do payments and refunds work?", enabled=True, max_queries=3)
        assert len(result) >= 2
        assert all(isinstance(q, str) and q.strip() for q in result)


class TestPlannerNode:
    @patch("app.agents.planner.get_settings")
    def test_skips_without_research_mode(self, mock_settings):
        mock_settings.return_value = MagicMock(rag_planner_enabled=False)
        state: AgentState = {"message": "test", "research_mode": False}
        result = planner_node(state)
        assert result.get("sub_queries") is None

    @patch("app.agents.planner.decompose_queries")
    @patch("app.agents.planner.get_settings")
    def test_sets_sub_queries_in_research_mode(self, mock_settings, mock_decompose):
        mock_settings.return_value = MagicMock(rag_planner_enabled=True, rag_planner_max_queries=3)
        mock_decompose.return_value = ["q1", "q2"]
        state: AgentState = {"message": "complex question", "research_mode": True, "model_id": None}
        result = planner_node(state)
        assert result["sub_queries"] == ["q1", "q2"]


class TestRouteAfterPlanner:
    def test_always_retrieve(self):
        assert route_after_planner({}) == "retrieve"
