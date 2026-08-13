"""Gated CocoIndex dual-write shadow pilot for canonical connector indexing."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.config import get_settings
from app.indexing.versioned_upsert import upsert_chunks_versioned
from app.ingestion.common import chunk_text
from app.logging import get_logger
from app.vectordb.collections import ensure_collection

logger = get_logger(__name__)


@dataclass(frozen=True)
class CanonicalSourceRecord:
    tenant_id: int
    project_id: int
    source_type: str
    source_name: str
    source_url: str
    text: str
    source_updated_at: datetime | None = None
    metadata: dict[str, Any] | None = None


def cocoindex_pilot_enabled() -> bool:
    return get_settings().cocoindex_pilot_enabled


def cocoindex_pilot_strict() -> bool:
    return get_settings().cocoindex_pilot_strict


def index_canonical_record(record: CanonicalSourceRecord) -> int:
    """Write production collection, optionally dual-write shadow pilot collection."""
    count = _index_via_versioned_upsert(record)
    if not cocoindex_pilot_enabled():
        return count

    settings = get_settings()
    pilot_collection = settings.cocoindex_pilot_collection
    started = time.perf_counter()
    try:
        import cocoindex as coco  # noqa: F401 — optional dependency probe

        _ = coco
        ensure_collection(collection_name=pilot_collection)
        shadow_count = _index_via_versioned_upsert(record, collection_name=pilot_collection)
        latency_ms = int((time.perf_counter() - started) * 1000)
        logger.info(
            "cocoindex_pilot_write_ok",
            collection=pilot_collection,
            latency_ms=latency_ms,
            chunks=shadow_count,
            tenant_id=record.tenant_id,
            project_id=record.project_id,
            source_name=record.source_name,
            source_type=record.source_type,
        )
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        logger.warning(
            "cocoindex_pilot_write_fail",
            collection=pilot_collection,
            latency_ms=latency_ms,
            error=str(exc),
            strict=cocoindex_pilot_strict(),
            tenant_id=record.tenant_id,
            project_id=record.project_id,
            source_name=record.source_name,
            source_type=record.source_type,
        )
        if cocoindex_pilot_strict():
            raise
    return count


def _index_via_versioned_upsert(
    record: CanonicalSourceRecord,
    *,
    collection_name: str | None = None,
) -> int:
    chunks_raw = chunk_text(record.text)
    chunks = [{"text": t, "metadata": record.metadata or {}} for t in chunks_raw]
    return upsert_chunks_versioned(
        tenant_id=record.tenant_id,
        project_id=record.project_id,
        source_type=record.source_type,
        source_name=record.source_name,
        source_url=record.source_url,
        chunks=chunks,
        source_updated_at=record.source_updated_at,
        collection_name=collection_name,
    )
