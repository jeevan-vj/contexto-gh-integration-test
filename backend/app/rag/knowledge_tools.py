"""Tenant-scoped knowledge search tools (A4 / MCP parity)."""

from __future__ import annotations

from app.config import get_settings
from app.llm import get_embeddings
from app.vectordb.search import search_chunks, search_chunks_by_source


def search_knowledge(
    query: str,
    *,
    tenant_id: int,
    project_id: int | None = None,
    limit: int | None = None,
) -> list[dict]:
    """Semantic search; returns Qdrant chunk dicts."""
    if not query or not query.strip():
        return []

    settings = get_settings()
    if limit is None:
        limit = settings.rag_top_k

    embeddings = get_embeddings(settings)
    vector = embeddings.embed_query(query.strip())
    return search_chunks(
        query_vector=vector,
        tenant_id=tenant_id,
        project_id=project_id,
        limit=limit,
    )


def get_document_chunks(
    *,
    tenant_id: int,
    source_name: str,
    project_id: int | None = None,
    source_type: str | None = None,
) -> list[dict]:
    """Return all chunks for a source name (tenant-scoped)."""
    if not source_name or not source_name.strip():
        return []

    return search_chunks_by_source(
        tenant_id=tenant_id,
        source_name=source_name.strip(),
        source_type=source_type,
        project_id=project_id,
    )
