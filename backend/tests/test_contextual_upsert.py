"""TDD: upsert embeds contextual text but stores raw chunk_text (C2)."""

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from app.config import Settings
from app.ingestion.common import upsert_chunks


@contextmanager
def _patch_upsert():
    with (
        patch("app.ingestion.common.get_settings") as mock_common_settings,
        patch("app.indexing.versioned_upsert.get_settings") as mock_settings,
        patch("app.indexing.versioned_upsert.get_embeddings") as mock_embed,
        patch("app.indexing.versioned_upsert.get_qdrant_client") as mock_qdrant,
        patch("app.indexing.versioned_upsert.update_tenant_index_metadata"),
        patch("app.indexing.versioned_upsert.delete_stale_source_revisions"),
        patch("app.indexing.versioned_upsert.expand_parent_child_chunks", side_effect=lambda chunks, **_k: chunks),
    ):
        settings = Settings(
            rag_contextual_retrieval_enabled=True,
            rag_hybrid_search_enabled=False,
            rag_kg_enabled=False,
            rag_context_graph_enabled=False,
            rag_parent_child_chunks_enabled=False,
            use_celery=False,
        )
        mock_common_settings.return_value = settings
        mock_settings.return_value = settings
        mock_embed.return_value.embed_documents = MagicMock(return_value=[[0.1] * 8])
        mock_qdrant.return_value.upsert = MagicMock()
        yield mock_embed


class TestContextualUpsert:
    def test_embed_documents_receive_contextual_text(self):
        with _patch_upsert() as mock_embed:
            upsert_chunks(
                tenant_id=1,
                project_id=1,
                source_name="orders.md",
                source_type="document",
                source_url="/orders.md",
                chunks=[{"text": "Refund policy is 30 days.", "metadata": {"section_title": "Returns"}}],
            )
            embed_arg = mock_embed.return_value.embed_documents.call_args[0][0]
            assert len(embed_arg) == 1
            assert "orders.md" in embed_arg[0]
            assert "Returns" in embed_arg[0]
            assert "Refund policy" in embed_arg[0]

    def test_qdrant_payload_keeps_raw_chunk_text(self):
        with _patch_upsert() as _mock_embed:
            with patch("app.indexing.versioned_upsert.get_qdrant_client") as mock_qdrant:
                mock_qdrant.return_value.upsert = MagicMock()
                upsert_chunks(
                    tenant_id=1,
                    project_id=1,
                    source_name="orders.md",
                    source_type="document",
                    source_url="/orders.md",
                    chunks=[{"text": "Raw body only."}],
                )
                points = mock_qdrant.return_value.upsert.call_args[1]["points"]
                assert points[0].payload["chunk_text"] == "Raw body only."
