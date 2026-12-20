"""Retrieval expands vector seeds through the incident context graph."""

import json
from datetime import datetime
from unittest.mock import MagicMock, patch

from app.agents.retrieval import retrieval_node
from app.agents.state import AgentState
from app.api.sessions import _message_to_out


def _settings(*, context_graph=True):
    mock_settings = MagicMock()
    mock_settings.rag_top_k = 5
    mock_settings.rag_hybrid_search_enabled = False
    mock_settings.rag_reranker_enabled = False
    mock_settings.rag_expansion_min_chunks = 1
    mock_settings.rag_expansion_score_threshold = 0.0
    mock_settings.rag_kg_enabled = False
    mock_settings.rag_dense_prefetch_limit = 20
    mock_settings.rag_sparse_prefetch_limit = 20
    mock_settings.rag_verify_enabled = False
    mock_settings.rag_grade_evidence_enabled = False
    mock_settings.rag_llm_grade_enabled = False
    mock_settings.rag_agent_tools_enabled = False
    mock_settings.policy_mode_strict = True
    mock_settings.agent_default_mode = "pipeline"
    mock_settings.rag_recency_decay_enabled = False
    mock_settings.rag_context_graph_enabled = context_graph
    mock_settings.context_graph_max_hops = 3
    return mock_settings


class TestContextGraphRetrieval:
    @patch("app.agents.retrieval.search_incident_context")
    @patch("app.agents.retrieval.get_settings")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_vector_seed_expands_to_prior_resolution(
        self,
        mock_get_embeddings,
        mock_search,
        mock_get_settings,
        mock_graph_search,
    ):
        mock_get_settings.return_value = _settings(context_graph=True)
        mock_get_embeddings.return_value.embed_query.return_value = [0.1] * 8
        mock_search.return_value = [
            {
                "id": "c-jira",
                "score": 0.91,
                "payload": {
                    "tenant_id": "1",
                    "project_id": "10",
                    "source_type": "jira_issue",
                    "chunk_text": "OPS-123 checkout outage",
                    "metadata": {"issue_key": "OPS-123"},
                },
            }
        ]
        mock_graph_search.return_value = (
            [
                {
                    "id": "c-res",
                    "score": 0.88,
                    "payload": {
                        "tenant_id": "1",
                        "project_id": "10",
                        "source_type": "resolved_incident",
                        "chunk_text": "Approved fix for OPS-123 DB pool saturation",
                        "metadata": {"issue_key": "OPS-123"},
                    },
                }
            ],
            {"used": True, "result_count": 1, "latency_ms": 4, "degraded": False},
        )

        state: AgentState = {
            "message": "Need fix for OPS-123 checkout outage",
            "tenant_id": 1,
            "project_id": 10,
        }
        result = retrieval_node(state)
        ids = [chunk["id"] for chunk in result["retrieved_chunks"]]
        assert "c-res" in ids
        assert result["context_graph_used"] is True
        assert result["context_graph_result_count"] == 1
        assert result["context_graph_degraded"] is False
        kwargs = mock_graph_search.call_args.kwargs
        assert "c-jira" in kwargs["seed_chunk_ids"]
        assert kwargs["tenant_id"] == 1
        assert kwargs["project_id"] == 10

    @patch("app.agents.retrieval.search_incident_context")
    @patch("app.agents.retrieval.get_settings")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_overlapping_chunk_keeps_graph_facts(
        self,
        mock_get_embeddings,
        mock_search,
        mock_get_settings,
        mock_graph_search,
    ):
        mock_get_settings.return_value = _settings(context_graph=True)
        mock_get_embeddings.return_value.embed_query.return_value = [0.1] * 8
        mock_search.return_value = [
            {
                "id": "c-jira",
                "score": 0.91,
                "payload": {
                    "tenant_id": "1",
                    "project_id": "10",
                    "source_type": "jira_issue",
                    "chunk_text": "OPS-123 checkout outage",
                },
            }
        ]
        mock_graph_search.return_value = (
            [
                {
                    "id": "c-jira",
                    "score": 0.7,
                    "payload": {
                        "tenant_id": "1",
                        "project_id": "10",
                        "source_type": "jira_issue",
                        "chunk_text": "OPS-123 checkout outage",
                    },
                    "context_graph": {
                        "hops": 2,
                        "path_rel_types": ["RESOLVED_BY", "SUPPORTED_BY"],
                        "root_causes": ["replay window"],
                        "actions": ["set window to 420"],
                        "verification": "retry stayed inside the window",
                    },
                }
            ],
            {"used": True, "result_count": 1, "latency_ms": 4, "degraded": False},
        )

        result = retrieval_node({"message": "OPS-123", "tenant_id": 1, "project_id": 10})
        chunk = next(item for item in result["retrieved_chunks"] if item["id"] == "c-jira")
        graph = chunk["context_graph"]
        assert graph["root_causes"] == ["replay window"]
        assert graph["actions"] == ["set window to 420"]
        assert graph["verification"] == "retry stayed inside the window"

    @patch("app.agents.retrieval.search_incident_context")
    @patch("app.agents.retrieval.get_settings")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_foreign_tenant_graph_hits_are_rejected(
        self,
        mock_get_embeddings,
        mock_search,
        mock_get_settings,
        mock_graph_search,
    ):
        mock_get_settings.return_value = _settings(context_graph=True)
        mock_get_embeddings.return_value.embed_query.return_value = [0.1] * 8
        mock_search.return_value = [
            {
                "id": "c-home",
                "score": 0.9,
                "payload": {"tenant_id": "1", "project_id": "10", "chunk_text": "home"},
            }
        ]
        mock_graph_search.return_value = (
            [
                {
                    "id": "c-foreign",
                    "score": 0.95,
                    "payload": {
                        "tenant_id": "2",
                        "project_id": "10",
                        "source_type": "resolved_incident",
                        "chunk_text": "foreign resolution",
                    },
                }
            ],
            {"used": True, "result_count": 1, "latency_ms": 3, "degraded": False},
        )

        result = retrieval_node({"message": "OPS-123", "tenant_id": 1, "project_id": 10})
        ids = [chunk["id"] for chunk in result["retrieved_chunks"]]
        assert "c-foreign" not in ids

    @patch("app.agents.retrieval.search_incident_context")
    @patch("app.agents.retrieval.get_settings")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_graph_unavailable_falls_back_to_vector(
        self,
        mock_get_embeddings,
        mock_search,
        mock_get_settings,
        mock_graph_search,
    ):
        mock_get_settings.return_value = _settings(context_graph=True)
        mock_get_embeddings.return_value.embed_query.return_value = [0.1] * 8
        mock_search.return_value = [
            {
                "id": "c-vec",
                "score": 0.8,
                "payload": {"tenant_id": "1", "project_id": "10", "chunk_text": "vector only"},
            }
        ]
        mock_graph_search.return_value = (
            [],
            {"used": False, "result_count": 0, "latency_ms": 1, "degraded": True},
        )

        result = retrieval_node({"message": "checkout outage", "tenant_id": 1, "project_id": 10})
        assert result["retrieved_chunks"][0]["id"] == "c-vec"
        assert result["context_graph_degraded"] is True
        assert result["insufficient_evidence"] is False


def test_session_message_keeps_graph_facts():
    msg = MagicMock()
    msg.id = 1
    msg.role = "assistant"
    msg.content = "answer"
    msg.created_at = datetime(2026, 12, 15, 2, 0, 0)
    msg.parent_message_id = None
    msg.attachments = []
    msg.citations_json = None
    msg.confidence = 0.6
    msg.model_id = "ollama/llama3.2:1b"
    msg.status = "completed"
    msg.run_id = None
    msg.agent_trace_json = json.dumps(
        {
            "context_graph_used": True,
            "context_graph_result_count": 6,
            "context_graph_root_causes": ["replay window"],
            "context_graph_actions": ["set window to 420"],
        }
    )
    out = _message_to_out(msg)
    assert out.context_graph_used is True
    assert out.context_graph_result_count == 6
    assert out.context_graph_root_causes == ["replay window"]
    assert out.context_graph_actions == ["set window to 420"]
