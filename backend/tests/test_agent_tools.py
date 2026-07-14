"""TDD: agent_tools node merges tool results in research mode (J4/A4)."""

from unittest.mock import MagicMock, patch

from app.agents.agent_tools import agent_tools_node, route_after_retrieve_with_tools
from app.agents.state import AgentState


class TestAgentToolsNode:
    @patch("app.agents.agent_tools.get_settings")
    @patch("app.agents.agent_tools.search_knowledge")
    def test_skips_when_not_research_mode(self, mock_search, mock_settings):
        mock_settings.return_value = MagicMock(rag_agent_tools_enabled=False)
        state: AgentState = {
            "message": "refunds",
            "tenant_id": 1,
            "retrieved_chunks": [{"id": "a", "score": 0.8, "payload": {}}],
        }
        result = agent_tools_node(state)
        assert result["tool_call_count"] == 0
        mock_search.assert_not_called()
        assert len(result["retrieved_chunks"]) == 1

    @patch("app.agents.agent_tools.get_settings")
    @patch("app.agents.agent_tools.search_knowledge")
    def test_merges_tool_chunks_in_research_mode(self, mock_search, mock_settings):
        mock_settings.return_value = MagicMock(
            rag_agent_tools_enabled=False,
            rag_max_tool_calls=2,
        )
        mock_search.return_value = [
            {"id": "tool-1", "score": 0.95, "payload": {"chunk_text": "from tool"}},
        ]
        state: AgentState = {
            "message": "refunds",
            "tenant_id": 1,
            "project_id": 1,
            "research_mode": True,
            "retrieved_chunks": [{"id": "vec-1", "score": 0.5, "payload": {}}],
        }
        result = agent_tools_node(state)
        assert result["tool_call_count"] == 1
        ids = {c["id"] for c in result["retrieved_chunks"]}
        assert "tool-1" in ids
        assert "vec-1" in ids


class TestRouteAfterRetrieve:
    def test_routes_to_agent_tools(self):
        assert route_after_retrieve_with_tools({"error_node": None}) == "agent_tools"

    def test_error_path(self):
        assert route_after_retrieve_with_tools({"error_node": "retrieve"}) == "end_on_error"
