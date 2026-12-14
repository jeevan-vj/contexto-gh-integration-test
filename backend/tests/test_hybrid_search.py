"""Tests for hybrid search (sparse embeddings, hybrid query, re-ranker providers)."""

from unittest.mock import MagicMock, patch

import pytest
from qdrant_client.http import models as qm

from app.agents.metrics import PipelineMetrics, extract_metrics
from app.agents.rerank import rerank_chunks, rerank_node
from app.agents.state import AgentState

# ---------------------------------------------------------------------------
# Sparse embeddings
# ---------------------------------------------------------------------------

class TestSparseEmbeddings:
    @patch("app.vectordb.sparse._get_sparse_model")
    def test_embed_sparse_returns_qdrant_sparse_vectors(self, mock_model):
        from app.vectordb.sparse import embed_sparse

        mock_emb = MagicMock()
        mock_emb.indices.tolist.return_value = [0, 5, 12]
        mock_emb.values.tolist.return_value = [0.3, 0.8, 0.1]
        mock_model.return_value.embed.return_value = [mock_emb, mock_emb]

        result = embed_sparse(["hello world", "test text"])

        assert len(result) == 2
        assert isinstance(result[0], qm.SparseVector)
        assert result[0].indices == [0, 5, 12]
        assert result[0].values == [0.3, 0.8, 0.1]

    @patch("app.vectordb.sparse._get_sparse_model")
    def test_embed_sparse_query_returns_single_vector(self, mock_model):
        from app.vectordb.sparse import embed_sparse_query

        mock_emb = MagicMock()
        mock_emb.indices.tolist.return_value = [1, 7]
        mock_emb.values.tolist.return_value = [0.5, 0.9]
        mock_model.return_value.query_embed.return_value = [mock_emb]

        result = embed_sparse_query("search query")

        assert isinstance(result, qm.SparseVector)
        assert result.indices == [1, 7]
        assert result.values == [0.5, 0.9]


# ---------------------------------------------------------------------------
# Hybrid search in search_chunks
# ---------------------------------------------------------------------------

class TestHybridSearch:
    @patch("app.vectordb.search.get_settings")
    @patch("app.vectordb.search.get_qdrant_client")
    def test_dense_only_when_hybrid_disabled(self, mock_client_fn, mock_settings):
        from app.vectordb.search import search_chunks

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = False
        settings.rag_top_k = 5
        settings.rag_score_threshold = 0.3
        settings.qdrant_collection = "test_coll"
        mock_settings.return_value = settings

        client = MagicMock()
        mock_client_fn.return_value = client
        client.query_points.return_value = MagicMock(points=[])

        search_chunks(query_vector=[0.1] * 10, tenant_id=1)

        call_kwargs = client.query_points.call_args[1]
        assert "prefetch" not in call_kwargs
        assert call_kwargs["query"] == [0.1] * 10

    @patch("app.vectordb.search.get_settings")
    @patch("app.vectordb.search.get_qdrant_client")
    def test_hybrid_uses_prefetch_rrf(self, mock_client_fn, mock_settings):
        from app.vectordb.search import search_chunks

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = True
        settings.rag_top_k = 5
        settings.rag_score_threshold = 0.3
        settings.rag_dense_prefetch_limit = 20
        settings.rag_sparse_prefetch_limit = 20
        settings.qdrant_collection = "test_coll"
        mock_settings.return_value = settings

        client = MagicMock()
        mock_client_fn.return_value = client
        client.query_points.return_value = MagicMock(points=[])

        sparse = qm.SparseVector(indices=[1, 2], values=[0.5, 0.6])
        search_chunks(query_vector=[0.1] * 10, tenant_id=1, sparse_vector=sparse)

        call_kwargs = client.query_points.call_args[1]
        assert "prefetch" in call_kwargs
        assert len(call_kwargs["prefetch"]) == 2
        assert isinstance(call_kwargs["query"], qm.FusionQuery)

    @patch("app.vectordb.search.get_settings")
    @patch("app.vectordb.search.get_qdrant_client")
    def test_hybrid_disabled_ignores_sparse_vector(self, mock_client_fn, mock_settings):
        from app.vectordb.search import search_chunks

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = False
        settings.rag_top_k = 5
        settings.rag_score_threshold = 0.3
        settings.qdrant_collection = "test_coll"
        mock_settings.return_value = settings

        client = MagicMock()
        mock_client_fn.return_value = client
        client.query_points.return_value = MagicMock(points=[])

        sparse = qm.SparseVector(indices=[1], values=[0.5])
        search_chunks(query_vector=[0.1] * 10, tenant_id=1, sparse_vector=sparse)

        call_kwargs = client.query_points.call_args[1]
        assert "prefetch" not in call_kwargs


# ---------------------------------------------------------------------------
# Reranker providers
# ---------------------------------------------------------------------------

class TestRerankProviders:
    def _make_chunks(self, n=5):
        return [
            {"id": str(i), "score": 0.9 - i * 0.1, "payload": {"chunk_text": f"Content about topic {i}"}}
            for i in range(n)
        ]

    @patch("app.agents.rerank._rerank_cohere")
    def test_rerank_chunks_dispatches_cohere(self, mock_cohere):
        settings = MagicMock(rag_reranker_provider="cohere")
        chunks = self._make_chunks()
        mock_cohere.return_value = chunks[:3]

        result = rerank_chunks("query", chunks, top_k=3, settings=settings)

        mock_cohere.assert_called_once_with("query", chunks, 3, settings)
        assert len(result) == 3

    @patch("app.agents.rerank._rerank_flashrank")
    def test_rerank_chunks_dispatches_flashrank(self, mock_flash):
        settings = MagicMock(rag_reranker_provider="flashrank")
        chunks = self._make_chunks()
        mock_flash.return_value = chunks[:3]

        result = rerank_chunks("query", chunks, top_k=3, settings=settings)

        mock_flash.assert_called_once_with("query", chunks, 3, settings)
        assert len(result) == 3

    def test_rerank_chunks_unknown_provider_raises(self):
        settings = MagicMock(rag_reranker_provider="unknown")
        with pytest.raises(ValueError, match="Unknown reranker provider"):
            rerank_chunks("query", [{"id": "1", "score": 0.9, "payload": {"chunk_text": "x"}}], top_k=3, settings=settings)

    def test_rerank_chunks_empty_input(self):
        settings = MagicMock(rag_reranker_provider="cohere")
        result = rerank_chunks("query", [], top_k=3, settings=settings)
        assert result == []

    @patch("app.agents.rerank.rerank_chunks")
    @patch("app.agents.rerank.get_settings")
    def test_cohere_reranker_integration(self, mock_settings, mock_rerank):
        """Test that cohere reranker is called with correct args from the node."""
        mock_settings.return_value = MagicMock(
            rag_reranker_enabled=True,
            rag_reranker_provider="cohere",
            rag_rerank_top_k=3,
        )
        chunks = self._make_chunks(5)
        mock_rerank.return_value = [
            {**chunks[2], "rerank_score": 0.95},
            {**chunks[0], "rerank_score": 0.88},
            {**chunks[4], "rerank_score": 0.72},
        ]

        state: AgentState = {"message": "test query", "tenant_id": 1, "retrieved_chunks": chunks}
        result = rerank_node(state)

        assert result["rerank_used"] is True
        assert len(result["retrieved_chunks"]) == 3
        mock_rerank.assert_called_once_with(
            query="test query", chunks=chunks, top_k=3, settings=mock_settings.return_value
        )

    @patch("app.agents.rerank.rerank_chunks", side_effect=RuntimeError("model download failed"))
    @patch("app.agents.rerank.get_settings")
    def test_rerank_node_degrades_gracefully_on_error(self, mock_settings, mock_rerank):
        """A reranker failure (e.g. model download / API error) must not crash the
        pipeline — it should fall back to the original retrieved chunks."""
        mock_settings.return_value = MagicMock(
            rag_reranker_enabled=True,
            rag_reranker_provider="flashrank",
            rag_rerank_top_k=3,
        )
        chunks = self._make_chunks(5)

        state: AgentState = {"message": "q", "tenant_id": 1, "retrieved_chunks": chunks}
        result = rerank_node(state)

        assert result["rerank_used"] is False
        assert result["rerank_degraded"] is True
        # Original chunks and their order are preserved for synthesis.
        assert result["retrieved_chunks"] == chunks
        assert result.get("insufficient_evidence") is not True


# ---------------------------------------------------------------------------
# Collection setup
# ---------------------------------------------------------------------------

class TestCollectionHybridSetup:
    @patch("app.vectordb.collections.get_settings")
    @patch("app.vectordb.collections.get_qdrant_client")
    def test_creates_hybrid_collection_when_enabled(self, mock_client_fn, mock_settings):
        from app.vectordb.collections import ensure_collection

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = True
        settings.qdrant_collection = "test_coll"
        settings.embedding_provider = "openai"
        mock_settings.return_value = settings

        client = MagicMock()
        mock_client_fn.return_value = client
        client.get_collections.return_value = MagicMock(collections=[])

        ensure_collection(vector_size=1536)

        call_kwargs = client.create_collection.call_args[1]
        assert "dense" in call_kwargs["vectors_config"]
        assert "sparse" in call_kwargs["sparse_vectors_config"]

    @patch("app.vectordb.collections.get_settings")
    @patch("app.vectordb.collections.get_qdrant_client")
    def test_creates_single_vector_collection_when_disabled(self, mock_client_fn, mock_settings):
        from app.vectordb.collections import ensure_collection

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = False
        settings.qdrant_collection = "test_coll"
        settings.embedding_provider = "openai"
        mock_settings.return_value = settings

        client = MagicMock()
        mock_client_fn.return_value = client
        client.get_collections.return_value = MagicMock(collections=[])

        ensure_collection(vector_size=1536)

        call_kwargs = client.create_collection.call_args[1]
        assert isinstance(call_kwargs["vectors_config"], qm.VectorParams)

    @patch("app.vectordb.collections.get_settings")
    @patch("app.vectordb.collections.get_qdrant_client")
    def test_validates_existing_hybrid_collection(self, mock_client_fn, mock_settings):
        from app.vectordb.collections import EmbeddingDimensionMismatchError, ensure_collection

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = True
        settings.qdrant_collection = "test_coll"
        settings.embedding_provider = "openai"
        mock_settings.return_value = settings

        client = MagicMock()
        mock_client_fn.return_value = client

        mock_coll = MagicMock()
        mock_coll.name = "test_coll"
        client.get_collections.return_value = MagicMock(collections=[mock_coll])

        mock_info = MagicMock()
        mock_info.config.params.vectors = qm.VectorParams(size=1536, distance=qm.Distance.COSINE)
        mock_info.config.params.sparse_vectors = None
        client.get_collection.return_value = mock_info

        with pytest.raises(EmbeddingDimensionMismatchError, match="migrate"):
            ensure_collection(vector_size=1536)


# ---------------------------------------------------------------------------
# Ingestion dual vectors
# ---------------------------------------------------------------------------

class TestIngestionDualVectors:
    @patch("app.vectordb.delete.get_qdrant_client")
    @patch("app.ingestion.common._update_tenant_index_metadata")
    @patch("app.ingestion.common.get_qdrant_client")
    @patch("app.ingestion.common.get_embeddings")
    @patch("app.ingestion.common.get_settings")
    def test_single_vector_when_hybrid_disabled(
        self, mock_settings, mock_embeddings_fn, mock_client_fn, mock_update_meta, mock_delete_client
    ):
        from app.ingestion.common import upsert_chunks

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = False
        settings.rag_kg_enabled = False
        settings.qdrant_collection = "test"
        mock_settings.return_value = settings

        mock_embed = MagicMock()
        mock_embed.embed_documents.return_value = [[0.1] * 10]
        mock_embeddings_fn.return_value = mock_embed

        client = MagicMock()
        mock_client_fn.return_value = client

        upsert_chunks(
            tenant_id=1, project_id=1, source_type="document",
            source_name="doc.pdf", source_url="/doc.pdf",
            chunks=[{"text": "hello"}],
        )

        points = client.upsert.call_args[1]["points"]
        assert isinstance(points[0].vector, list)

    @patch("app.vectordb.delete.get_qdrant_client")
    @patch("app.ingestion.common._update_tenant_index_metadata")
    @patch("app.ingestion.common.get_qdrant_client")
    @patch("app.ingestion.common.get_embeddings")
    @patch("app.ingestion.common.get_settings")
    def test_named_vectors_when_hybrid_enabled(
        self, mock_settings, mock_embeddings_fn, mock_client_fn, mock_update_meta, mock_delete_client
    ):
        from app.ingestion.common import upsert_chunks

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = True
        settings.rag_kg_enabled = False
        settings.qdrant_collection = "test"
        mock_settings.return_value = settings

        mock_embed = MagicMock()
        mock_embed.embed_documents.return_value = [[0.1] * 10]
        mock_embeddings_fn.return_value = mock_embed

        client = MagicMock()
        mock_client_fn.return_value = client

        sparse_vec = qm.SparseVector(indices=[1, 2], values=[0.5, 0.6])
        with patch("app.vectordb.sparse.embed_sparse", return_value=[sparse_vec]):
            upsert_chunks(
                tenant_id=1, project_id=1, source_type="document",
                source_name="doc.pdf", source_url="/doc.pdf",
                chunks=[{"text": "hello"}],
            )

        points = client.upsert.call_args[1]["points"]
        assert isinstance(points[0].vector, dict)
        assert "dense" in points[0].vector
        assert "sparse" in points[0].vector


# ---------------------------------------------------------------------------
# Retrieval node with hybrid
# ---------------------------------------------------------------------------

class TestRetrievalNodeHybrid:
    @patch("app.agents.retrieval.get_settings")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_passes_sparse_vector_when_hybrid_enabled(self, mock_embed_fn, mock_search, mock_settings):
        from app.agents.retrieval import retrieval_node

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = True
        settings.rag_reranker_enabled = False
        settings.rag_top_k = 5
        settings.rag_expansion_min_chunks = 2
        settings.rag_expansion_score_threshold = 0.6
        mock_settings.return_value = settings

        mock_embed = MagicMock()
        mock_embed.embed_query.return_value = [0.1] * 10
        mock_embed_fn.return_value = mock_embed

        mock_search.return_value = [
            {"id": "1", "score": 0.9, "payload": {"chunk_text": "A"}},
            {"id": "2", "score": 0.8, "payload": {"chunk_text": "B"}},
        ]

        sparse_vec = qm.SparseVector(indices=[1], values=[0.5])
        with patch("app.agents.retrieval._make_sparse_query_vector", return_value=sparse_vec):
            state: AgentState = {"message": "How to setup auth?", "tenant_id": 1, "project_id": 1}
            result = retrieval_node(state)

        call_kwargs = mock_search.call_args[1]
        assert call_kwargs["sparse_vector"] is sparse_vec
        assert result["hybrid_search_used"] is True

    @patch("app.agents.retrieval.get_settings")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_no_sparse_vector_when_hybrid_disabled(self, mock_embed_fn, mock_search, mock_settings):
        from app.agents.retrieval import retrieval_node

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = False
        settings.rag_reranker_enabled = False
        settings.rag_top_k = 5
        settings.rag_expansion_min_chunks = 2
        settings.rag_expansion_score_threshold = 0.6
        mock_settings.return_value = settings

        mock_embed = MagicMock()
        mock_embed.embed_query.return_value = [0.1] * 10
        mock_embed_fn.return_value = mock_embed

        mock_search.return_value = [
            {"id": "1", "score": 0.9, "payload": {"chunk_text": "A"}},
            {"id": "2", "score": 0.8, "payload": {"chunk_text": "B"}},
        ]

        state: AgentState = {"message": "How to setup auth?", "tenant_id": 1}
        result = retrieval_node(state)

        call_kwargs = mock_search.call_args[1]
        assert call_kwargs["sparse_vector"] is None
        assert result["hybrid_search_used"] is False

    @patch("app.agents.retrieval.get_settings")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_over_fetches_when_reranker_enabled(self, mock_embed_fn, mock_search, mock_settings):
        from app.agents.retrieval import retrieval_node

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = False
        settings.rag_reranker_enabled = True
        settings.rag_top_k = 5
        settings.rag_rerank_top_k = 5
        settings.rag_rerank_candidate_multiplier = 3
        settings.rag_expansion_min_chunks = 2
        settings.rag_expansion_score_threshold = 0.6
        mock_settings.return_value = settings

        mock_embed = MagicMock()
        mock_embed.embed_query.return_value = [0.1] * 10
        mock_embed_fn.return_value = mock_embed

        mock_search.return_value = [
            {"id": str(i), "score": 0.9 - i * 0.05, "payload": {"chunk_text": f"C{i}"}}
            for i in range(15)
        ]

        state: AgentState = {"message": "How to setup auth?", "tenant_id": 1}
        retrieval_node(state)

        call_kwargs = mock_search.call_args[1]
        assert call_kwargs["limit"] == 15  # 5 * 3


# ---------------------------------------------------------------------------
# Metrics integration
# ---------------------------------------------------------------------------

class TestMetricsHybridRerank:
    def test_extract_metrics_captures_hybrid_flag(self):
        result = {
            "retrieved_chunks": [{"id": "1", "score": 0.9}],
            "final_answer": {"confidence": 0.8, "citations": [], "used_general_knowledge": False},
            "node_timings": {"retrieve": 100, "rerank": 20},
            "hybrid_search_used": True,
            "rerank_used": True,
        }
        m = extract_metrics(result)
        assert m.hybrid_search_used is True
        assert m.rerank_used is True

    def test_extract_metrics_defaults_when_missing(self):
        result = {
            "retrieved_chunks": [],
            "final_answer": {"confidence": 0.0, "citations": []},
            "node_timings": {},
        }
        m = extract_metrics(result)
        assert m.hybrid_search_used is False
        assert m.rerank_used is False

    def test_pipeline_metrics_log_includes_hybrid_fields(self):
        m = PipelineMetrics(hybrid_search_used=True, rerank_used=True, rerank_provider="cohere")
        with patch("app.agents.metrics.logger") as mock_logger:
            m.log_summary()
            call_kwargs = mock_logger.info.call_args[1]
            assert call_kwargs["hybrid_search_used"] is True
            assert call_kwargs["rerank_used"] is True
            assert call_kwargs["rerank_provider"] == "cohere"


# ---------------------------------------------------------------------------
# Full graph integration with rerank node
# ---------------------------------------------------------------------------

class TestGraphWithRerank:
    @patch("app.agents.synthesis.get_chat_llm_for_request")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_graph_includes_rerank_node(self, mock_embed_fn, mock_search, mock_chat):
        """The compiled graph should route through rerank between retrieve and synthesis."""
        mock_embed = MagicMock()
        mock_embed.embed_query.return_value = [0.1] * 1536
        mock_embed_fn.return_value = mock_embed

        mock_search.return_value = [
            {"id": "c1", "score": 0.9, "payload": {"chunk_text": "Auth guide", "source_name": "auth.pdf", "source_type": "document"}},
        ]

        mock_llm = MagicMock()
        mock_chat.return_value = mock_llm
        mock_resp = MagicMock()
        mock_resp.content = '{"answer": "Configure OAuth2.", "confidence": 0.9, "citation_ids": ["c1"], "has_sufficient_evidence": true}'
        mock_llm.invoke.return_value = mock_resp

        from app.agents.graph import compile_graph
        graph = compile_graph()
        result = graph.invoke({"message": "How to configure auth?", "tenant_id": 1, "project_id": 1})

        assert "rerank" in result.get("node_timings", {})
        assert result["final_answer"]["answer"] == "Configure OAuth2."
