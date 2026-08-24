"""Context-graph projection enqueue is gated and source-type scoped."""

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from app.config import Settings
from app.indexing.versioned_upsert import upsert_chunks_versioned


@contextmanager
def _patch_upsert():
    with (
        patch("app.indexing.versioned_upsert.get_settings") as mock_settings,
        patch("app.indexing.versioned_upsert.get_embeddings") as mock_embed,
        patch("app.indexing.versioned_upsert.get_qdrant_client") as mock_qdrant,
        patch("app.indexing.versioned_upsert.update_tenant_index_metadata"),
        patch("app.indexing.versioned_upsert.delete_stale_source_revisions"),
        patch("app.indexing.versioned_upsert.expand_parent_child_chunks", side_effect=lambda chunks, **_k: chunks),
        patch("app.indexing.versioned_upsert.enqueue_context_graph_projection") as mock_enqueue,
    ):
        mock_embed.return_value.embed_documents.return_value = [[0.1] * 8]
        mock_qdrant.return_value.upsert = MagicMock()
        yield mock_enqueue, mock_settings


class TestContextGraphEnqueue:
    def test_skips_when_disabled(self):
        with _patch_upsert() as (mock_enqueue, mock_settings):
            mock_settings.return_value = Settings(
                rag_context_graph_enabled=False,
                rag_kg_enabled=False,
                use_celery=True,
                rag_hybrid_search_enabled=False,
                rag_parent_child_chunks_enabled=False,
                rag_contextual_retrieval_enabled=False,
            )
            upsert_chunks_versioned(
                tenant_id=1,
                project_id=1,
                source_name="OPS/OPS-123",
                source_type="jira_issue",
                source_url="https://jira.example.com/browse/OPS-123",
                chunks=[{"text": "outage", "metadata": {"issue_key": "OPS-123"}}],
            )
            mock_enqueue.assert_not_called()

    def test_enqueues_jira_issue_when_enabled(self):
        with _patch_upsert() as (mock_enqueue, mock_settings):
            mock_settings.return_value = Settings(
                rag_context_graph_enabled=True,
                rag_kg_enabled=False,
                use_celery=True,
                rag_hybrid_search_enabled=False,
                rag_parent_child_chunks_enabled=False,
                rag_contextual_retrieval_enabled=False,
            )
            upsert_chunks_versioned(
                tenant_id=1,
                project_id=1,
                source_name="OPS/OPS-123",
                source_type="jira_issue",
                source_url="https://jira.example.com/browse/OPS-123",
                chunks=[{"text": "outage", "metadata": {"issue_key": "OPS-123"}}],
            )
            mock_enqueue.assert_called_once()
            kwargs = mock_enqueue.call_args.kwargs
            assert kwargs["source_type"] == "jira_issue"
            assert kwargs["source_name"] == "OPS/OPS-123"

    def test_does_not_enqueue_generic_documents(self):
        with _patch_upsert() as (mock_enqueue, mock_settings):
            mock_settings.return_value = Settings(
                rag_context_graph_enabled=True,
                rag_kg_enabled=False,
                use_celery=True,
                rag_hybrid_search_enabled=False,
                rag_parent_child_chunks_enabled=False,
                rag_contextual_retrieval_enabled=False,
            )
            upsert_chunks_versioned(
                tenant_id=1,
                project_id=1,
                source_name="doc.md",
                source_type="document",
                source_url="/doc.md",
                chunks=[{"text": "hello", "metadata": {}}],
            )
            mock_enqueue.assert_not_called()

    def test_enqueues_github_issue_and_issue_keyed_document(self):
        with _patch_upsert() as (mock_enqueue, mock_settings):
            mock_settings.return_value = Settings(
                rag_context_graph_enabled=True,
                rag_kg_enabled=False,
                use_celery=True,
                rag_hybrid_search_enabled=False,
                rag_parent_child_chunks_enabled=False,
                rag_contextual_retrieval_enabled=False,
            )
            upsert_chunks_versioned(
                tenant_id=1,
                project_id=1,
                source_name="shopmax/checkout#912",
                source_type="github_issue",
                source_url="https://github.com/shopmax/checkout/issues/912",
                chunks=[{"text": "timeout", "metadata": {"repo": "shopmax/checkout", "issue_number": 912}}],
            )
            upsert_chunks_versioned(
                tenant_id=1,
                project_id=1,
                source_name="SHOP-2201-checkout-timeout.md",
                source_type="document",
                source_url="/docs/SHOP-2201-checkout-timeout.md",
                chunks=[{"text": "pool", "metadata": {"issue_key": "SHOP-2201"}}],
            )
            types = [call.kwargs["source_type"] for call in mock_enqueue.call_args_list]
            assert "github_issue" in types
            assert "document" in types
