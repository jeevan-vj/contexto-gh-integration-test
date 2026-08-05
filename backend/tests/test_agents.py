from unittest.mock import MagicMock, patch

import pytest

from app.agents.gatekeeper import gatekeeper_node
from app.agents.graph import _clarify_node, _route_after_gatekeeper, _route_after_rerank, compile_graph
from app.agents.rerank import rerank_node
from app.agents.retrieval import retrieval_node, _merge_and_dedupe_chunks
from app.agents.state import AgentState
from app.agents.verify import route_after_verify
from app.agents.synthesis import (
    synthesis_node,
    _build_evidence_with_ids,
    _build_citations_from_ids,
    INSUFFICIENT_EVIDENCE_RESPONSE,
)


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

        assert mock_search.called
        call_kwargs = mock_search.call_args[1]
        assert call_kwargs["tenant_id"] == 1
        assert call_kwargs["project_id"] == 2
        assert "retrieved_chunks" in result
        assert len(result["retrieved_chunks"]) == 1
        assert result["insufficient_evidence"] is False

    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_handles_no_results_sets_insufficient_evidence(self, mock_get_embeddings, mock_search):
        mock_embeddings_instance = MagicMock()
        mock_get_embeddings.return_value = mock_embeddings_instance
        mock_embeddings_instance.embed_query.return_value = [0.1] * 1536
        mock_search.return_value = []

        state: AgentState = {"message": "Obscure question", "tenant_id": 1}
        result = retrieval_node(state)

        assert result["retrieved_chunks"] == []
        assert result["insufficient_evidence"] is True

    @patch("app.agents.retrieval.get_settings")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_boosts_resolved_incident_chunks_for_similar_issue(
        self,
        mock_get_embeddings,
        mock_search,
        mock_get_settings,
    ):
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
        mock_get_settings.return_value = mock_settings

        mock_embeddings_instance = MagicMock()
        mock_get_embeddings.return_value = mock_embeddings_instance
        mock_embeddings_instance.embed_query.return_value = [0.1] * 1536

        mock_search.return_value = [
            {
                "id": "doc-1",
                "score": 0.92,
                "payload": {"source_type": "document", "chunk_text": "General checkout guide"},
            },
            {
                "id": "inc-1",
                "score": 0.61,
                "payload": {
                    "source_type": "resolved_incident",
                    "chunk_text": "OPS-123 checkout outage due to DB pool saturation",
                    "metadata": {"issue_key": "OPS-123"},
                },
            },
        ]

        state: AgentState = {"message": "Need fix for OPS-123 checkout outage", "tenant_id": 1}
        result = retrieval_node(state)

        assert result["retrieved_chunks"][0]["payload"]["source_type"] == "resolved_incident"

    @patch("app.agents.retrieval.get_settings")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_respects_top_k_from_config(self, mock_get_embeddings, mock_search, mock_get_settings):
        mock_settings = MagicMock()
        mock_settings.rag_top_k = 5
        mock_settings.rag_hybrid_search_enabled = False
        mock_settings.rag_reranker_enabled = False
        mock_settings.rag_expansion_min_chunks = 2
        mock_settings.rag_expansion_score_threshold = 0.6
        mock_get_settings.return_value = mock_settings

        mock_embeddings_instance = MagicMock()
        mock_get_embeddings.return_value = mock_embeddings_instance
        mock_embeddings_instance.embed_query.return_value = [0.1] * 1536

        mock_search.return_value = [
            {"id": str(i), "score": 0.9 - i * 0.05, "payload": {"chunk_text": f"Content {i}"}}
            for i in range(10)
        ]

        state: AgentState = {"message": "Test query", "tenant_id": 1}
        result = retrieval_node(state)

        assert len(result["retrieved_chunks"]) == 5

    def test_merge_and_dedupe_keeps_highest_score(self):
        chunks1 = [
            {"id": "a", "score": 0.8, "payload": {}},
            {"id": "b", "score": 0.7, "payload": {}},
        ]
        chunks2 = [
            {"id": "a", "score": 0.9, "payload": {}},
            {"id": "c", "score": 0.6, "payload": {}},
        ]

        merged = _merge_and_dedupe_chunks([chunks1, chunks2])

        assert len(merged) == 3
        assert merged[0]["id"] == "a"
        assert merged[0]["score"] == 0.9
        ids = [c["id"] for c in merged]
        assert "b" in ids
        assert "c" in ids


class TestSynthesisNode:
    @patch("app.agents.synthesis.get_chat_llm_for_request")
    def test_synthesizes_answer_from_chunks_with_citation_ids(self, mock_get_chat):
        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "Auth is configured via OAuth2.", "confidence": 0.85, "citation_ids": ["chunk-1"], "has_sufficient_evidence": true}'
        mock_llm.invoke.return_value = mock_response

        state: AgentState = {
            "message": "How to configure auth?",
            "tenant_id": 1,
            "retrieved_chunks": [
                {"id": "chunk-1", "score": 0.9, "payload": {"chunk_text": "OAuth2 setup guide", "source_name": "guide.pdf", "source_type": "document", "source_url": "/docs/guide.pdf"}},
            ],
        }
        result = synthesis_node(state)

        assert "final_answer" in result
        assert result["final_answer"]["answer"] == "Auth is configured via OAuth2."
        assert result["final_answer"]["confidence"] == 0.85
        assert len(result["final_answer"]["citations"]) == 1
        assert result["final_answer"]["citations"][0]["source_name"] == "guide.pdf"

    @patch("app.agents.synthesis.get_chat_llm_for_request")
    def test_handles_non_json_response_returns_insufficient(self, mock_get_chat):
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

        assert INSUFFICIENT_EVIDENCE_RESPONSE in result["final_answer"]["answer"]
        assert result["final_answer"]["confidence"] == 0.0

    @patch("app.agents.synthesis.get_chat_llm_for_request")
    def test_rejects_unknown_citation_ids(self, mock_get_chat):
        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "Answer here.", "confidence": 0.8, "citation_ids": ["unknown-id", "chunk-1"], "has_sufficient_evidence": true}'
        mock_llm.invoke.return_value = mock_response

        state: AgentState = {
            "message": "Test question",
            "tenant_id": 1,
            "retrieved_chunks": [
                {"id": "chunk-1", "score": 0.9, "payload": {"chunk_text": "Content", "source_name": "doc.pdf", "source_type": "document"}},
            ],
        }
        result = synthesis_node(state)

        assert len(result["final_answer"]["citations"]) == 1
        assert result["final_answer"]["citations"][0]["source_name"] == "doc.pdf"

    @patch("app.agents.synthesis.get_chat_llm_for_request")
    def test_returns_insufficient_evidence_when_llm_reports_insufficient(self, mock_get_chat):
        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "Cannot answer.", "confidence": 0.2, "citation_ids": [], "has_sufficient_evidence": false}'
        mock_llm.invoke.return_value = mock_response

        state: AgentState = {
            "message": "Unknown topic",
            "tenant_id": 1,
            "retrieved_chunks": [
                {"id": "chunk-1", "score": 0.5, "payload": {"chunk_text": "Unrelated content", "source_name": "doc.pdf", "source_type": "document"}},
            ],
        }
        result = synthesis_node(state)

        assert INSUFFICIENT_EVIDENCE_RESPONSE in result["final_answer"]["answer"]
        assert result["final_answer"]["confidence"] == 0.0
        assert result["final_answer"]["citations"] == []

    def test_returns_insufficient_evidence_when_chunks_empty(self):
        state: AgentState = {"message": "Unknown topic", "tenant_id": 1, "retrieved_chunks": []}
        result = synthesis_node(state)

        assert INSUFFICIENT_EVIDENCE_RESPONSE in result["final_answer"]["answer"]
        assert result["final_answer"]["citations"] == []
        assert result["final_answer"]["confidence"] == 0.0

    def test_returns_insufficient_evidence_when_flag_set(self):
        state: AgentState = {
            "message": "Unknown topic",
            "tenant_id": 1,
            "retrieved_chunks": [],
            "insufficient_evidence": True,
        }
        result = synthesis_node(state)

        assert INSUFFICIENT_EVIDENCE_RESPONSE in result["final_answer"]["answer"]
        assert result["final_answer"]["confidence"] == 0.0

    @patch("app.agents.synthesis.get_chat_llm_for_request")
    def test_extracts_video_timestamps_in_citations(self, mock_get_chat):
        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "See video.", "confidence": 0.9, "citation_ids": ["v1"], "has_sufficient_evidence": true}'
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
        assert len(result["final_answer"]["citations"]) == 1
        assert result["final_answer"]["citations"][0]["start_time"] == 60.0
        assert result["final_answer"]["citations"][0]["end_time"] == 120.0

    @patch("app.agents.synthesis.get_settings")
    @patch("app.agents.synthesis.get_chat_llm_for_request")
    def test_caps_citations_to_max(self, mock_get_chat, mock_get_settings):
        mock_settings = MagicMock()
        mock_settings.rag_max_citations = 2
        mock_settings.rag_allow_general_knowledge = False
        mock_settings.rag_require_citation_for_claims = True
        mock_settings.rag_max_prompt_chars = 30000
        mock_settings.rag_synthesis_max_retries = 1
        mock_settings.llm_provider = "openai"
        mock_get_settings.return_value = mock_settings

        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "Answer.", "confidence": 0.9, "citation_ids": ["c1", "c2", "c3", "c4"], "has_sufficient_evidence": true}'
        mock_llm.invoke.return_value = mock_response

        state: AgentState = {
            "message": "Question",
            "tenant_id": 1,
            "retrieved_chunks": [
                {"id": f"c{i}", "score": 0.9, "payload": {"chunk_text": f"Content {i}", "source_name": f"doc{i}.pdf", "source_type": "document"}}
                for i in range(1, 5)
            ],
        }
        result = synthesis_node(state)

        assert len(result["final_answer"]["citations"]) == 2

    def test_build_evidence_with_ids_creates_lookup(self):
        chunks = [
            {"id": "chunk-1", "score": 0.9, "payload": {"chunk_text": "Content 1", "source_name": "doc1.pdf", "source_type": "document", "page": 5}},
            {"id": "chunk-2", "score": 0.8, "payload": {"chunk_text": "Content 2", "source_name": "doc2.pdf", "source_type": "video", "video_start_time": 10.0}},
        ]

        evidence, lookup = _build_evidence_with_ids(chunks)

        assert len(evidence) == 2
        assert len(lookup) == 2
        assert "chunk-1" in lookup
        assert "chunk-2" in lookup
        assert lookup["chunk-1"]["source_name"] == "doc1.pdf"
        assert lookup["chunk-2"]["source_type"] == "video"

    def test_build_citations_from_ids_maps_correctly(self):
        chunk_lookup = {
            "c1": {"source_name": "doc1.pdf", "source_type": "document", "snippet": "text1", "source_url": "/url1", "page": 1, "start_time": None, "end_time": None},
            "c2": {"source_name": "doc2.pdf", "source_type": "document", "snippet": "text2", "source_url": "/url2", "page": 2, "start_time": None, "end_time": None},
        }

        citations = _build_citations_from_ids(["c1", "c2"], chunk_lookup, max_citations=5)

        assert len(citations) == 2
        assert citations[0]["source_name"] == "doc1.pdf"
        assert citations[1]["source_name"] == "doc2.pdf"

    def test_build_citations_from_ids_rejects_unknown(self):
        chunk_lookup = {
            "c1": {"source_name": "doc1.pdf", "source_type": "document", "snippet": "text1", "source_url": "/url1", "page": 1, "start_time": None, "end_time": None},
        }

        citations = _build_citations_from_ids(["unknown", "c1"], chunk_lookup, max_citations=5)

        assert len(citations) == 1
        assert citations[0]["source_name"] == "doc1.pdf"

    def test_build_citations_from_ids_dedupes(self):
        chunk_lookup = {
            "c1": {"source_name": "doc1.pdf", "source_type": "document", "snippet": "text1", "source_url": "/url1", "page": 1, "start_time": None, "end_time": None},
        }

        citations = _build_citations_from_ids(["c1", "c1", "c1"], chunk_lookup, max_citations=5)

        assert len(citations) == 1


class TestGraphRouting:
    def test_routes_to_clarify_when_needed(self):
        state: AgentState = {"message": "hi", "tenant_id": 1, "needs_clarification": True}
        assert _route_after_gatekeeper(state) == "clarify"

    def test_routes_to_planner_when_valid(self):
        state: AgentState = {"message": "Valid question", "tenant_id": 1, "needs_clarification": False}
        assert _route_after_gatekeeper(state) == "planner"

    def test_routes_to_planner_when_not_set(self):
        state: AgentState = {"message": "Question", "tenant_id": 1}
        assert _route_after_gatekeeper(state) == "planner"

    def test_routes_to_triage_when_mode_selected(self):
        state: AgentState = {
            "message": "Investigate prod outage",
            "tenant_id": 1,
            "agent_mode": "triage",
            "needs_clarification": False,
        }
        assert _route_after_gatekeeper(state) == "triage"


class TestClarifyNode:
    @patch("app.agents.graph.get_stream_queue", return_value=None)
    @patch("app.agents.graph.get_config", return_value={})
    def test_returns_clarification_message(self, _cfg, _queue):
        state: AgentState = {"message": "hi", "tenant_id": 1, "clarification": "Please be more specific."}
        result = _clarify_node(state)

        assert result["final_answer"]["answer"] == "Please be more specific."
        assert result["final_answer"]["confidence"] == 1.0
        assert result["final_answer"]["citations"] == []

    @patch("app.agents.graph.get_stream_queue", return_value=None)
    @patch("app.agents.graph.get_config", return_value={})
    def test_default_clarification(self, _cfg, _queue):
        state: AgentState = {"message": "hi", "tenant_id": 1}
        result = _clarify_node(state)

        assert "clarify" in result["final_answer"]["answer"].lower()


class TestRerankNode:
    @patch("app.agents.rerank.get_settings")
    def test_passthrough_when_disabled(self, mock_settings):
        mock_settings.return_value = MagicMock(rag_reranker_enabled=False)
        chunks = [
            {"id": "1", "score": 0.9, "payload": {"chunk_text": "A"}},
            {"id": "2", "score": 0.8, "payload": {"chunk_text": "B"}},
        ]
        state: AgentState = {"message": "test", "tenant_id": 1, "retrieved_chunks": chunks}
        result = rerank_node(state)
        assert result["retrieved_chunks"] == chunks
        assert result["rerank_used"] is False

    @patch("app.agents.rerank.get_settings")
    def test_passthrough_when_no_chunks(self, mock_settings):
        mock_settings.return_value = MagicMock(rag_reranker_enabled=True)
        state: AgentState = {"message": "test", "tenant_id": 1, "retrieved_chunks": []}
        result = rerank_node(state)
        assert result["retrieved_chunks"] == []
        assert result["rerank_used"] is False

    @patch("app.agents.rerank.rerank_chunks")
    @patch("app.agents.rerank.get_settings")
    def test_reranks_and_trims(self, mock_settings, mock_rerank):
        mock_settings.return_value = MagicMock(
            rag_reranker_enabled=True,
            rag_reranker_provider="flashrank",
            rag_rerank_top_k=2,
        )
        input_chunks = [
            {"id": "1", "score": 0.9, "payload": {"chunk_text": "A"}},
            {"id": "2", "score": 0.8, "payload": {"chunk_text": "B"}},
            {"id": "3", "score": 0.7, "payload": {"chunk_text": "C"}},
        ]
        mock_rerank.return_value = [
            {"id": "2", "score": 0.8, "payload": {"chunk_text": "B"}, "rerank_score": 0.95},
            {"id": "1", "score": 0.9, "payload": {"chunk_text": "A"}, "rerank_score": 0.82},
        ]
        state: AgentState = {"message": "test", "tenant_id": 1, "retrieved_chunks": input_chunks}
        result = rerank_node(state)

        assert result["rerank_used"] is True
        assert len(result["retrieved_chunks"]) == 2
        assert result["retrieved_chunks"][0]["id"] == "2"

    def test_route_after_rerank_to_grade(self):
        state: AgentState = {"message": "test", "tenant_id": 1}
        assert _route_after_rerank(state) == "grade"

    def test_route_after_rerank_error(self):
        state: AgentState = {"message": "test", "tenant_id": 1, "error_node": "rerank"}
        assert _route_after_rerank(state) == "end_on_error"


class TestVerifyRouting:
    def test_route_after_verify_to_retrieve(self):
        state: AgentState = {"verification_needs_retry": True}
        assert route_after_verify(state) == "retrieve"

    def test_route_after_verify_to_end(self):
        state: AgentState = {"verification_needs_retry": False}
        assert route_after_verify(state) == "end"


class TestCompiledGraph:
    def test_graph_compiles(self):
        graph = compile_graph()
        assert graph is not None

    @patch("app.agents.synthesis.get_chat_llm_for_request")
    @patch("app.agents.verify.get_settings")
    @patch("app.agents.verify.get_chat_llm_for_request")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_full_flow_valid_query(self, mock_get_embeddings, mock_search, mock_verify_llm, mock_verify_settings, mock_get_chat):
        mock_embeddings_instance = MagicMock()
        mock_get_embeddings.return_value = mock_embeddings_instance
        mock_embeddings_instance.embed_query.return_value = [0.1] * 1536

        mock_search.return_value = [
            {"id": "chunk-1", "score": 0.9, "payload": {"chunk_text": "Auth guide content", "source_name": "auth.pdf", "source_type": "document"}},
        ]

        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_response = MagicMock()
        mock_response.content = '{"answer": "Configure OAuth2.", "confidence": 0.9, "citation_ids": ["chunk-1"], "has_sufficient_evidence": true}'
        mock_llm.invoke.return_value = mock_response
        mock_verify_settings.return_value = MagicMock(
            rag_verify_enabled=True,
            rag_verify_faithfulness_threshold=0.6,
            rag_max_verify_passes=1,
        )
        mock_verify_llm_instance = MagicMock()
        mock_verify_llm.return_value = mock_verify_llm_instance
        mock_verify_llm_instance.invoke.return_value = MagicMock(
            content='{"faithfulness": 1.0, "supported": ["Configure OAuth2."], "unsupported": []}'
        )

        graph = compile_graph()
        result = graph.invoke({"message": "How do I configure authentication?", "tenant_id": 1, "project_id": 1})

        assert result["needs_clarification"] is False
        assert "final_answer" in result
        assert result["final_answer"]["answer"] == "Configure OAuth2."
        assert result["verification"]["faithfulness"] == 1.0

    def test_full_flow_clarification_needed(self):
        graph = compile_graph()
        result = graph.invoke({"message": "hi", "tenant_id": 1})

        assert result["needs_clarification"] is True
        assert "final_answer" in result
        assert result["final_answer"]["citations"] == []

    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_full_flow_insufficient_evidence(self, mock_get_embeddings, mock_search):
        mock_embeddings_instance = MagicMock()
        mock_get_embeddings.return_value = mock_embeddings_instance
        mock_embeddings_instance.embed_query.return_value = [0.1] * 1536
        mock_search.return_value = []

        graph = compile_graph()
        result = graph.invoke({"message": "What is the meaning of life?", "tenant_id": 1})

        assert result["insufficient_evidence"] is True
        assert "final_answer" in result
        assert INSUFFICIENT_EVIDENCE_RESPONSE in result["final_answer"]["answer"]
        assert result["final_answer"]["confidence"] == 0.0


class TestEmbeddingDimensionValidation:
    @patch("app.vectordb.collections.get_qdrant_client")
    @patch("app.vectordb.collections.get_embeddings")
    def test_dimension_mismatch_raises_error(self, mock_get_embeddings, mock_get_client):
        from app.vectordb.collections import ensure_collection, EmbeddingDimensionMismatchError

        mock_embeddings = MagicMock()
        mock_embeddings.embed_query.return_value = [0.1] * 768
        mock_get_embeddings.return_value = mock_embeddings

        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        mock_collection = MagicMock()
        mock_collection.name = "knowledge_chunks"
        mock_client.get_collections.return_value = MagicMock(collections=[mock_collection])

        from qdrant_client.http import models as qm
        mock_collection_info = MagicMock()
        mock_collection_info.config.params.vectors = qm.VectorParams(size=1536, distance=qm.Distance.COSINE)
        mock_client.get_collection.return_value = mock_collection_info

        with pytest.raises(EmbeddingDimensionMismatchError) as exc_info:
            ensure_collection(vector_size=768)

        assert "1536" in str(exc_info.value)
        assert "768" in str(exc_info.value)

    @patch("app.vectordb.collections.get_qdrant_client")
    def test_creates_collection_with_correct_dimension(self, mock_get_client):
        from app.vectordb.collections import ensure_collection

        mock_client = MagicMock()
        mock_get_client.return_value = mock_client
        mock_client.get_collections.return_value = MagicMock(collections=[])

        result = ensure_collection(vector_size=1536)

        assert result == 1536
        mock_client.create_collection.assert_called_once()
        call_kwargs = mock_client.create_collection.call_args[1]
        assert call_kwargs["vectors_config"].size == 1536
