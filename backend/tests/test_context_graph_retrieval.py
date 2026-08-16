"""Retrieval expands vector seeds through the incident context graph."""

from unittest.mock import MagicMock, patch

from app.agents.retrieval import retrieval_node
from app.agents.state import AgentState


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
