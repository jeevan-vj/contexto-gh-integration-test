"""TDD: KG Celery enqueue gated by rag_kg_enabled (R3)."""

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from app.config import Settings
from app.ingestion.common import upsert_chunks


@contextmanager
def _patch_ingest_deps():
    with (
        patch("app.ingestion.common.get_settings") as mock_common_settings,
        patch("app.indexing.versioned_upsert.get_settings") as mock_settings,
        patch("app.indexing.versioned_upsert.get_embeddings") as mock_embed,
        patch("app.indexing.versioned_upsert.get_qdrant_client") as mock_qdrant,
        patch("app.indexing.versioned_upsert.update_tenant_index_metadata"),
        patch("app.indexing.versioned_upsert.delete_stale_source_revisions"),
        patch("app.indexing.versioned_upsert.expand_parent_child_chunks", side_effect=lambda chunks, **_k: chunks),
        patch("app.background.tasks.kg.process_kg_extraction") as mock_kg_task,
    ):
        settings = Settings(
            rag_kg_enabled=False,
            rag_context_graph_enabled=False,
            use_celery=True,
            rag_hybrid_search_enabled=False,
            rag_parent_child_chunks_enabled=False,
            rag_contextual_retrieval_enabled=False,
        )
        mock_common_settings.return_value = settings
        mock_settings.return_value = settings
        mock_embed.return_value.embed_documents.return_value = [[0.1] * 8]
        mock_qdrant.return_value.upsert = MagicMock()
        yield mock_kg_task, mock_settings


class TestKgEnqueue:
    def test_skips_kg_when_disabled(self):
        with _patch_ingest_deps() as (mock_kg_task, mock_settings):
            mock_settings.return_value = Settings(rag_kg_enabled=False, use_celery=True)
            upsert_chunks(
                tenant_id=1,
                project_id=1,
                source_name="doc.md",
                source_type="document",
                source_url="/doc.md",
                chunks=[{"text": "hello"}],
            )
            mock_kg_task.delay.assert_not_called()

    def test_enqueues_kg_when_enabled(self):
        with _patch_ingest_deps() as (mock_kg_task, mock_settings):
            mock_settings.return_value = Settings(rag_kg_enabled=True, use_celery=True)
            upsert_chunks(
                tenant_id=1,
                project_id=1,
                source_name="doc.md",
                source_type="document",
                source_url="/doc.md",
                chunks=[{"text": "hello"}],
            )
            mock_kg_task.delay.assert_called_once()
