"""Async document ingest helpers (E5)."""

from __future__ import annotations


def should_queue_async_ingest(*, file_size_bytes: int, settings) -> bool:
    if settings.async_ingest_enabled:
        return True
    return file_size_bytes >= settings.async_ingest_min_bytes
