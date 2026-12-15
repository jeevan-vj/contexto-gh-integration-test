"""LLM and embedding health + RAG index metadata."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.config import get_settings
from app.llm.health import probe_chat_health, probe_embedding_health
from app.models.db import Tenant
from app.security.tenant import enforce_tenant_access
from app.timeutil import utc_isoformat

router = APIRouter(prefix="/api/llm", tags=["llm"])


@router.get("/status")
def llm_status(current_user: dict = Depends(get_current_user)) -> dict:
    """Chat + embedding provider health and active RAG profile."""
    settings = get_settings()
    return {
        "rag_profile": settings.rag_profile,
        "rag_hybrid_search_enabled": settings.rag_hybrid_search_enabled,
        "rag_reranker_enabled": settings.rag_reranker_enabled,
        "rag_kg_enabled": settings.rag_kg_enabled,
        "chat": probe_chat_health(settings),
        "embedding": probe_embedding_health(settings),
    }


@router.get("/index-metadata/{tenant_id}")
def tenant_index_metadata(
    tenant_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Embedding model used for this tenant's vector index (J3 banner)."""
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    tenant = db.scalar(select(Tenant).where(Tenant.id == tenant_id))
    if tenant is None:
        return {"tenant_id": tenant_id, "indexed": False}

    settings = get_settings()
    return {
        "tenant_id": tenant_id,
        "indexed": tenant.index_embedding_model is not None,
        "index_embedding_provider": tenant.index_embedding_provider,
        "index_embedding_model": tenant.index_embedding_model,
        "index_updated_at": utc_isoformat(tenant.index_updated_at) if tenant.index_updated_at else None,
        "current_embedding_provider": settings.embedding_provider,
        "current_embedding_model": _current_embedding_model(settings),
        "mismatch": _index_mismatch(tenant, settings),
    }


def _current_embedding_model(settings) -> str:
    from app.llm.health import _embedding_model_name  # noqa: PLC0415

    return _embedding_model_name(settings)


def _index_mismatch(tenant: Tenant, settings) -> bool:
    if not tenant.index_embedding_model:
        return False
    current = _current_embedding_model(settings)
    return (
        tenant.index_embedding_provider != settings.embedding_provider
        or tenant.index_embedding_model != current
    )
