"""Index fingerprint and stable chunk identity for vector correctness."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.config import Settings, get_settings
from app.llm.health import _embedding_model_name
from app.models.db import SessionLocal, Tenant

INDEX_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


def compute_index_fingerprint(settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    parts = [
        settings.embedding_provider,
        _embedding_model_name(settings),
        str(settings.rag_chunk_size),
        str(settings.rag_chunk_overlap),
        settings.rag_chunk_strategy,
        str(settings.rag_contextual_retrieval_enabled),
        str(settings.rag_parent_child_chunks_enabled),
        str(settings.rag_hybrid_search_enabled),
        settings.rag_sparse_model,
        "v1",
    ]
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()
    return digest[:32]


def stable_chunk_point_id(
    *,
    tenant_id: int,
    project_id: int,
    source_type: str,
    source_name: str,
    chunk_index: int,
    source_key: str | None = None,
) -> str:
    key = f"{tenant_id}:{project_id}:{source_type}:{source_key or source_name}:{chunk_index}"
    return str(uuid.uuid5(INDEX_NAMESPACE, key))


def new_source_revision() -> str:
    return uuid.uuid4().hex


def update_tenant_index_metadata(tenant_id: int, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    db = SessionLocal()
    try:
        tenant = db.scalar(select(Tenant).where(Tenant.id == tenant_id))
        if tenant is None:
            return
        tenant.index_embedding_provider = settings.embedding_provider
        tenant.index_embedding_model = _embedding_model_name(settings)
        tenant.index_fingerprint = compute_index_fingerprint(settings)
        tenant.index_updated_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()
    finally:
        db.close()
