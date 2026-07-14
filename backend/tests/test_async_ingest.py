"""TDD: async document ingest via Celery (E5)."""

from unittest.mock import MagicMock, patch

from app.ingestion.async_ingest import should_queue_async_ingest


class TestShouldQueueAsyncIngest:
    def test_queues_when_enabled(self):
        settings = MagicMock(async_ingest_enabled=True, async_ingest_min_bytes=1_000_000)
        assert should_queue_async_ingest(file_size_bytes=100, settings=settings) is True

    def test_queues_large_files_when_threshold_set(self):
        settings = MagicMock(async_ingest_enabled=False, async_ingest_min_bytes=500)
        assert should_queue_async_ingest(file_size_bytes=600, settings=settings) is True
        assert should_queue_async_ingest(file_size_bytes=100, settings=settings) is False
