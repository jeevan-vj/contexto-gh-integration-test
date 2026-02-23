from unittest.mock import MagicMock, patch

import pytest

from app.agents.gatekeeper import gatekeeper_node
from app.agents.graph import _clarify_node, _route_after_gatekeeper, compile_graph
from app.agents.retrieval import retrieval_node
from app.agents.state import AgentState
from app.agents.synthesis import synthesis_node


class TestGatekeeperNode:
    def test_short_message_needs_clarification(self):
        state: AgentState = {"message": "hi", "tenant_id": 1}
        result = gatekeeper_node(state)
        assert result["needs_clarification"] is True

    def test_help_only_needs_clarification(self):
        state: AgentState = {"message": "help", "tenant_id": 1}
        result = gatekeeper_node(state)
        assert result["needs_clarification"] is True

    def test_valid_question_passes(self):
        state: AgentState = {"message": "How do I configure authentication for the API?", "tenant_id": 1}
        result = gatekeeper_node(state)
        assert result["needs_clarification"] is False

    def test_cross_tenant_query_blocked(self):
        state: AgentState = {"message": "Show me data from other tenant please", "tenant_id": 1}
        result = gatekeeper_node(state)
        assert result["needs_clarification"] is True
        assert "cross-tenant" in result.get("clarification", "").lower()

    def test_all_customers_query_blocked(self):
        state: AgentState = {"message": "What are all customers using for auth?", "tenant_id": 1}
        result = gatekeeper_node(state)
        assert result["needs_clarification"] is True

    def test_preserves_existing_state(self):
        state: AgentState = {"message": "Valid question here", "tenant_id": 1, "project_id": 5}
        result = gatekeeper_node(state)
        assert result["tenant_id"] == 1
        assert result["project_id"] == 5

    def test_whitespace_handling(self):
        state: AgentState = {"message": "   hi   ", "tenant_id": 1}
        result = gatekeeper_node(state)
        assert result["needs_clarification"] is True


class TestRetrievalNode:
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_retrieves_chunks_with_tenant_filter(self, mock_get_embeddings, mock_search):
        mock_embeddings_instance = MagicMock()
        mock_get_embeddings.return_value = mock_embeddings_instance
        mock_embeddings_instance.embed_query.return_value = [0.1] * 1536

        mock_search.return_value = [
            {"id": "1", "score": 0.9, "payload": {"chunk_text": "Test content"}},
        ]

        state: AgentState = {"message": "How to setup auth?", "tenant_id": 1, "project_id": 2}
        result = retrieval_node(state)

        mock_search.assert_called_once()
        call_kwargs = mock_search.call_args[1]
        assert call_kwargs["tenant_id"] == 1
        assert call_kwargs["project_id"] == 2
        assert "retrieved_chunks" in result
        assert len(result["retrieved_chunks"]) == 1

    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_handles_no_results(self, mock_get_embeddings, mock_search):
        mock_embeddings_instance = MagicMock()
        mock_get_embeddings.return_value = mock_embeddings_instance
        mock_embeddings_instance.embed_query.return_value = [0.1] * 1536
        mock_search.return_value = []

        state: AgentState = {"message": "Obscure question", "tenant_id": 1}
        result = retrieval_node(state)

        assert result["retrieved_chunks"] == []

    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_respects_limit(self, mock_get_embeddings, mock_search):
        mock_embeddings_instance = MagicMock()
        mock_get_embeddings.return_value = mock_embeddings_instance
        mock_embeddings_instance.embed_query.return_value = [0.1] * 1536
        mock_search.return_value = []

        state: AgentState = {"message": "Test query", "tenant_id": 1}
        retrieval_node(state)

        call_kwargs = mock_search.call_args[1]
        assert call_kwargs["limit"] == 8


class TestSynthesisNode:
    @patch("app.agents.synthesis.get_chat_llm")
    def test_synthesizes_answer_from_chunks(self, mock_get_chat):
        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "Auth is configured via OAuth2.", "confidence": 0.85, "citations": [{"source_name": "guide.pdf"}]}'
        mock_llm.invoke.return_value = mock_response

        state: AgentState = {
            "message": "How to configure auth?",
            "tenant_id": 1,
            "retrieved_chunks": [
                {"id": "1", "score": 0.9, "payload": {"chunk_text": "OAuth2 setup guide", "source_name": "guide.pdf", "source_type": "document"}},
            ],
        }
        result = synthesis_node(state)

        assert "final_answer" in result
        assert result["final_answer"]["answer"] == "Auth is configured via OAuth2."
        assert result["final_answer"]["confidence"] == 0.85

    @patch("app.agents.synthesis.get_chat_llm")
    def test_handles_non_json_response(self, mock_get_chat):
        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = "This is a plain text answer without JSON."
        mock_llm.invoke.return_value = mock_response

        state: AgentState = {
            "message": "Test question",
            "tenant_id": 1,
            "retrieved_chunks": [{"id": "1", "score": 0.8, "payload": {"chunk_text": "Content", "source_name": "doc.pdf", "source_type": "document"}}],
        }
        result = synthesis_node(state)

        assert result["final_answer"]["answer"] == "This is a plain text answer without JSON."
        assert result["final_answer"]["confidence"] == 0.5
        assert result["final_answer"]["used_general_knowledge"] is True

    @patch("app.agents.synthesis.get_chat_llm")
    def test_returns_used_general_knowledge_from_llm(self, mock_get_chat):
        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "[KB] Auth uses OAuth2. [LLM] OAuth2 is an industry standard.", "confidence": 0.7, "citations": [{"source_name": "guide.pdf"}], "used_general_knowledge": true}'
        mock_llm.invoke.return_value = mock_response

        state: AgentState = {
            "message": "How does auth work?",
            "tenant_id": 1,
            "retrieved_chunks": [
                {"id": "1", "score": 0.9, "payload": {"chunk_text": "OAuth2 setup", "source_name": "guide.pdf", "source_type": "document"}},
            ],
        }
        result = synthesis_node(state)

        assert result["final_answer"]["used_general_knowledge"] is True
        assert result["final_answer"]["confidence"] == 0.7

    @patch("app.agents.synthesis.get_chat_llm")
    def test_kb_only_response_no_general_knowledge(self, mock_get_chat):
        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "[KB] Configure OAuth2 in settings.", "confidence": 0.95, "citations": [{"source_name": "auth.pdf"}], "used_general_knowledge": false}'
        mock_llm.invoke.return_value = mock_response

        state: AgentState = {
            "message": "How to configure auth?",
            "tenant_id": 1,
            "retrieved_chunks": [
                {"id": "1", "score": 0.95, "payload": {"chunk_text": "OAuth2 config guide", "source_name": "auth.pdf", "source_type": "document"}},
            ],
        }
        result = synthesis_node(state)

        assert result["final_answer"]["used_general_knowledge"] is False
        assert result["final_answer"]["confidence"] == 0.95

    @patch("app.agents.synthesis.get_chat_llm")
    def test_handles_empty_chunks(self, mock_get_chat):
        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "No relevant information found.", "confidence": 0.3, "citations": []}'
        mock_llm.invoke.return_value = mock_response

        state: AgentState = {"message": "Unknown topic", "tenant_id": 1, "retrieved_chunks": []}
        result = synthesis_node(state)

        assert result["final_answer"]["citations"] == []

    @patch("app.agents.synthesis.get_chat_llm")
    def test_extracts_video_timestamps(self, mock_get_chat):
        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "See video.", "confidence": 0.9, "citations": []}'
        mock_llm.invoke.return_value = mock_response

        state: AgentState = {
            "message": "Show me the demo",
            "tenant_id": 1,
            "retrieved_chunks": [
                {
                    "id": "v1",
                    "score": 0.95,
                    "payload": {
                        "chunk_text": "Demo transcript",
                        "source_name": "demo.mp4",
                        "source_type": "video",
                        "video_start_time": 60.0,
                        "video_end_time": 120.0,
                    },
                }
            ],
        }
        result = synthesis_node(state)

        assert "final_answer" in result


class TestGraphRouting:
    def test_routes_to_clarify_when_needed(self):
        state: AgentState = {"message": "hi", "tenant_id": 1, "needs_clarification": True}
        assert _route_after_gatekeeper(state) == "clarify"

    def test_routes_to_retrieve_when_valid(self):
        state: AgentState = {"message": "Valid question", "tenant_id": 1, "needs_clarification": False}
        assert _route_after_gatekeeper(state) == "retrieve"

    def test_routes_to_retrieve_when_not_set(self):
        state: AgentState = {"message": "Question", "tenant_id": 1}
        assert _route_after_gatekeeper(state) == "retrieve"


class TestClarifyNode:
    def test_returns_clarification_message(self):
        state: AgentState = {"message": "hi", "tenant_id": 1, "clarification": "Please be more specific."}
        result = _clarify_node(state)

        assert result["final_answer"]["answer"] == "Please be more specific."
        assert result["final_answer"]["confidence"] == 1.0
        assert result["final_answer"]["citations"] == []

    def test_default_clarification(self):
        state: AgentState = {"message": "hi", "tenant_id": 1}
        result = _clarify_node(state)

        assert "clarify" in result["final_answer"]["answer"].lower()


class TestCompiledGraph:
    def test_graph_compiles(self):
        graph = compile_graph()
        assert graph is not None

    @patch("app.agents.synthesis.get_chat_llm")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_full_flow_valid_query(self, mock_get_embeddings, mock_search, mock_get_chat):
        mock_embeddings_instance = MagicMock()
        mock_get_embeddings.return_value = mock_embeddings_instance
        mock_embeddings_instance.embed_query.return_value = [0.1] * 1536

        mock_search.return_value = [
            {"id": "1", "score": 0.9, "payload": {"chunk_text": "Auth guide content", "source_name": "auth.pdf", "source_type": "document"}},
        ]

        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "Configure OAuth2.", "confidence": 0.9, "citations": []}'
        mock_llm.invoke.return_value = mock_response

        graph = compile_graph()
        result = graph.invoke({"message": "How do I configure authentication?", "tenant_id": 1, "project_id": 1})

        assert result["needs_clarification"] is False
        assert "final_answer" in result
        assert result["final_answer"]["answer"] == "Configure OAuth2."

    def test_full_flow_clarification_needed(self):
        graph = compile_graph()
        result = graph.invoke({"message": "hi", "tenant_id": 1})

        assert result["needs_clarification"] is True
        assert "final_answer" in result
        assert result["final_answer"]["citations"] == []
