"""TDD: unified chunk size from settings."""

from unittest.mock import patch

from app.ingestion.common import chunk_text
from app.config import Settings


class TestChunkConfig:
    def test_chunk_text_uses_settings_sizes(self):
        settings = Settings(rag_chunk_size=400, rag_chunk_overlap=50)
        with patch("app.ingestion.common.get_settings", return_value=settings):
            chunks = chunk_text("word " * 200)
        assert len(chunks) >= 2
        assert all(len(c) <= 500 for c in chunks)
