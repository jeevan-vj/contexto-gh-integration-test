"""TDD: tenant-scoped knowledge tools (A4)."""

from unittest.mock import MagicMock, patch

from app.rag.knowledge_tools import get_document_chunks, search_knowledge


class TestSearchKnowledge:
    @patch("app.rag.knowledge_tools.search_chunks")
    @patch("app.rag.knowledge_tools.get_embeddings")
    def test_search_returns_chunks(self, mock_embed, mock_search):
        mock_embed.return_value.embed_query.return_value = [0.1] * 8
        mock_search.return_value = [
            {"id": "c1", "score": 0.9, "payload": {"chunk_text": "refund policy"}},
        ]

        result = search_knowledge("refunds", tenant_id=1, project_id=2, limit=5)

        assert len(result) == 1
        mock_search.assert_called_once()
        assert mock_search.call_args[1]["tenant_id"] == 1
        assert mock_search.call_args[1]["project_id"] == 2

    def test_rejects_empty_query(self):
        assert search_knowledge("", tenant_id=1) == []


class TestGetDocumentChunks:
    @patch("app.rag.knowledge_tools.search_chunks_by_source")
    def test_fetches_by_source_name(self, mock_by_source):
        mock_by_source.return_value = [{"id": "d1", "payload": {"chunk_text": "doc body"}}]

        chunks = get_document_chunks(tenant_id=1, source_name="spec.md", project_id=3)

        assert len(chunks) == 1
        mock_by_source.assert_called_once_with(
            tenant_id=1,
            source_name="spec.md",
            source_type=None,
            project_id=3,
        )

    def test_rejects_empty_source_name(self):
        assert get_document_chunks(tenant_id=1, source_name="  ") == []
