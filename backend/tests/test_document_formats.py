"""TDD: HTML and DOCX ingest (C4)."""

from pathlib import Path

import pytest

from app.ingestion.documents import ingest_document_file, supported_document_suffixes


class TestSupportedFormats:
    def test_includes_html_and_docx(self):
        suffixes = supported_document_suffixes()
        assert ".html" in suffixes
        assert ".docx" in suffixes


class TestHtmlIngest:
    def test_ingests_html_file(self, tmp_path):
        html = tmp_path / "page.html"
        html.write_text("<html><body><h1>Title</h1><p>Payment timeout after 30s.</p></body></html>")

        from unittest.mock import MagicMock, patch

        with (
            patch("app.ingestion.common.get_settings") as mock_settings,
            patch("app.ingestion.common.get_embeddings") as mock_embed,
            patch("app.ingestion.common.get_qdrant_client") as mock_qdrant,
            patch("app.ingestion.common._update_tenant_index_metadata"),
            patch("app.ingestion.common.delete_chunks_by_source"),
        ):
            mock_settings.return_value = MagicMock(
                rag_contextual_retrieval_enabled=False,
                rag_hybrid_search_enabled=False,
                rag_kg_enabled=False,
                use_celery=False,
                rag_chunk_size=900,
                rag_chunk_overlap=150,
            )
            mock_embed.return_value.embed_documents.return_value = [[0.1] * 8]
            mock_qdrant.return_value.upsert = MagicMock()

            count = ingest_document_file(
                file_path=html,
                tenant_id=1,
                project_id=1,
                source_url="/page.html",
            )
        assert count >= 1
