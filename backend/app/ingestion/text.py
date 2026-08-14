"""Shared plain-text / Markdown ingestion used by connectors and MCP."""

from __future__ import annotations

from datetime import datetime

from app.ingestion.common import chunk_text, upsert_chunks


def ingest_text_content(
    *,
    tenant_id: int,
    project_id: int,
    source_name: str,
    text: str,
    source_type: str = "document",
    source_url: str = "",
    extra_metadata: dict | None = None,
    source_updated_at: datetime | None = None,
) -> int:
    """Chunk and upsert plain text into the tenant/project knowledge base.

    Returns the number of chunks upserted. Empty/whitespace text is a no-op (0).
    Re-ingesting the same ``(tenant_id, project_id, source_type, source_name)``
    replaces the prior revision via versioned upsert.
    """
    if not text or not text.strip():
        return 0

    chunks_raw = chunk_text(text)
    chunks = [{"text": t, "metadata": extra_metadata or {}} for t in chunks_raw]
    return upsert_chunks(
        tenant_id=tenant_id,
        project_id=project_id,
        source_type=source_type,
        source_name=source_name,
        source_url=source_url,
        chunks=chunks,
        source_updated_at=source_updated_at,
    )
