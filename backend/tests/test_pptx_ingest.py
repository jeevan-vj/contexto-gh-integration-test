"""TDD: PPTX ingest (C4)."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.ingestion.documents import ingest_document_file, supported_document_suffixes


class TestPptxFormat:
    def test_suffix_included(self):
        assert ".pptx" in supported_document_suffixes()

    def test_ingests_pptx_slides(self, tmp_path):
        try:
            from pptx import Presentation
        except ImportError:
            pytest.skip("python-pptx not installed")

        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = "Payments"
        body = slide.placeholders[1]
        body.text = "Refunds within 30 days."
        path = tmp_path / "deck.pptx"
        prs.save(path)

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
                file_path=path,
                tenant_id=1,
                project_id=1,
                source_url="/deck.pptx",
            )
        assert count >= 1
