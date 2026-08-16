"""Local readiness and self-test diagnostics for tenant/project scope."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from qdrant_client.http import models as qm
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.deps_chat_auth import get_chat_principal
from app.config import Settings, get_settings
from app.context_graph.store import get_context_graph_store
from app.llm.health import probe_chat_health, probe_embedding_health
from app.models.db import IngestionJob, Project, ReindexJob, Tenant
from app.security.tenant import enforce_tenant_access
from app.vectordb.client import get_qdrant_client
from app.vectordb.collections import _EMBEDDING_MODEL_FIELD


CheckStatus = Literal["ok", "warn", "fail"]

router = APIRouter(prefix="/api/local", tags=["local"])


@router.get("/health")
def local_health(
    tenant_id: int | None = None,
    project_id: int | None = None,
    current_user: dict = Depends(get_chat_principal),
    db: Session = Depends(get_db),
) -> dict:
    if current_user.get("auth_type") == "api_key":
        api_key_tenant_id = current_user["api_key_tenant_id"]
        api_key_project_id = current_user.get("api_key_project_id")
        if tenant_id is None:
            tenant_id = api_key_tenant_id
        elif tenant_id != api_key_tenant_id:
            raise HTTPException(status_code=403, detail="Tenant mismatch for API key scope")

        if api_key_project_id is not None:
            if project_id is None:
                project_id = api_key_project_id
            elif project_id != api_key_project_id:
                raise HTTPException(status_code=403, detail="Project mismatch for API key scope")
    elif tenant_id is None:
        raise HTTPException(status_code=422, detail="tenant_id is required")

    assert tenant_id is not None
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    _validate_project_scope(db=db, tenant_id=tenant_id, project_id=project_id)

    settings = get_settings()
    checks: list[dict] = []

    checks.append(_database_check(db))

    chat_probe = probe_chat_health(settings)
    embedding_probe = probe_embedding_health(settings)
    checks.append(_provider_check(check_id="chat_provider", title="Chat provider", probe=chat_probe))
    checks.append(_provider_check(check_id="embedding_provider", title="Embedding provider", probe=embedding_probe))

    tenant = db.scalar(select(Tenant).where(Tenant.id == tenant_id))
    checks.append(_index_model_check(tenant=tenant, settings=settings))

    qdrant_check, has_chunks, qdrant_error = _qdrant_checks(
        tenant_id=tenant_id,
        project_id=project_id,
        collection_name=settings.qdrant_collection,
    )
    checks.append(qdrant_check)
    checks.append(_indexed_chunks_check(has_chunks=has_chunks, qdrant_error=qdrant_error))

    checks.append(_latest_ingestion_check(db=db, tenant_id=tenant_id, project_id=project_id))
    checks.append(_latest_reindex_check(db=db, tenant_id=tenant_id, project_id=project_id))

    maybe_local_warning = _local_kg_warning(settings)
    if maybe_local_warning:
        checks.append(maybe_local_warning)
    checks.append(_context_graph_check(settings))

    return {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "status": _overall_status(checks),
        "generated_at": datetime.now(UTC).isoformat(),
        "checks": checks,
    }


def _validate_project_scope(db: Session, tenant_id: int, project_id: int | None) -> None:
    if project_id is None:
        return
    project = db.scalar(select(Project).where(Project.id == project_id, Project.tenant_id == tenant_id))
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found for tenant")


def _database_check(db: Session) -> dict:
    try:
        db.execute(text("SELECT 1"))
        return _check(
            check_id="database",
            status="ok",
            title="Database connectivity",
            message="Database connection is healthy.",
        )
    except Exception as exc:
        return _check(
            check_id="database",
            status="fail",
            title="Database connectivity",
            message="Database check failed.",
            fix="Verify DATABASE_URL and that Postgres is running.",
            details=str(exc)[:200],
        )


def _provider_check(check_id: str, title: str, probe: dict) -> dict:
    provider = probe.get("provider", "unknown")
    model = probe.get("model", "unknown")
    if probe.get("ok", False):
        return _check(
            check_id=check_id,
            status="ok",
            title=title,
            message=f"{provider} ({model}) is reachable.",
        )
    detail = probe.get("error", "unknown_error")
    fix = "Verify provider credentials and model settings in .env."
    if detail == "ollama_unreachable":
        fix = "Start Ollama and verify OLLAMA_BASE_URL."
    elif detail == "not_configured":
        fix = "Set provider credentials/model values in .env."
    return _check(
        check_id=check_id,
        status="fail",
        title=title,
        message=f"{provider} ({model}) is unavailable.",
        fix=fix,
        details=str(detail),
    )


def _index_model_check(tenant: Tenant | None, settings: Settings) -> dict:
    if tenant is None:
        return _check(
            check_id="index_embedding_match",
            status="warn",
            title="Index embedding compatibility",
            message="Tenant metadata is missing.",
            fix="Create or re-open the tenant, then re-index data.",
        )

    if not tenant.index_embedding_model:
        return _check(
            check_id="index_embedding_match",
            status="warn",
            title="Index embedding compatibility",
            message="No index embedding metadata found yet.",
            fix="Ingest at least one source to initialize index metadata.",
        )

    current_model = _current_embedding_model(settings)
    mismatch = (
        tenant.index_embedding_provider != settings.embedding_provider
        or tenant.index_embedding_model != current_model
    )
    if mismatch:
        return _check(
            check_id="index_embedding_match",
            status="warn",
            title="Index embedding compatibility",
            message=(
                f"Index built with {tenant.index_embedding_provider}/{tenant.index_embedding_model} "
                f"but current settings use {settings.embedding_provider}/{current_model}."
            ),
            fix="Run re-index so query and index embeddings match.",
        )

    return _check(
        check_id="index_embedding_match",
        status="ok",
        title="Index embedding compatibility",
        message=f"Index model matches current embedding settings ({settings.embedding_provider}/{current_model}).",
    )


def _qdrant_checks(tenant_id: int, project_id: int | None, collection_name: str) -> tuple[dict, bool | None, str | None]:
    try:
        client = get_qdrant_client()
        client.get_collection(collection_name)
        has_chunks = _has_indexed_chunks(
            tenant_id=tenant_id,
            project_id=project_id,
            collection_name=collection_name,
        )
        return (
            _check(
                check_id="qdrant",
                status="ok",
                title="Vector database connectivity",
                message=f"Qdrant collection '{collection_name}' is reachable.",
            ),
            has_chunks,
            None,
        )
    except Exception as exc:
        return (
            _check(
                check_id="qdrant",
                status="fail",
                title="Vector database connectivity",
                message="Qdrant check failed.",
                fix="Verify QDRANT_URL and ensure Qdrant is running.",
                details=str(exc)[:200],
            ),
            None,
            str(exc)[:200],
        )


def _has_indexed_chunks(tenant_id: int, project_id: int | None, collection_name: str) -> bool:
    client = get_qdrant_client()
    must_conditions = [qm.FieldCondition(key="tenant_id", match=qm.MatchValue(value=str(tenant_id)))]
    if project_id is not None:
        must_conditions.append(qm.FieldCondition(key="project_id", match=qm.MatchValue(value=str(project_id))))

    points, _ = client.scroll(
        collection_name=collection_name,
        scroll_filter=qm.Filter(must=must_conditions),
        limit=1,
        with_payload=False,
        with_vectors=False,
    )
    return bool(points)


def _indexed_chunks_check(has_chunks: bool | None, qdrant_error: str | None) -> dict:
    if qdrant_error is not None:
        return _check(
            check_id="indexed_chunks",
            status="warn",
            title="Indexed content availability",
            message="Skipped indexed content check because Qdrant is unavailable.",
            fix="Resolve Qdrant connectivity and retry.",
        )
    if has_chunks:
        return _check(
            check_id="indexed_chunks",
            status="ok",
            title="Indexed content availability",
            message="At least one chunk is indexed for the selected scope.",
        )
    return _check(
        check_id="indexed_chunks",
        status="warn",
        title="Indexed content availability",
        message="No indexed chunks found for the selected scope.",
        fix="Upload a document or run a connector sync for this tenant/project.",
    )


def _latest_ingestion_check(db: Session, tenant_id: int, project_id: int | None) -> dict:
    query = select(IngestionJob).where(IngestionJob.tenant_id == tenant_id)
    if project_id is not None:
        query = query.where(IngestionJob.project_id == project_id)
    job = db.scalar(query.order_by(IngestionJob.created_at.desc()))
    if job is None:
        return _check(
            check_id="latest_ingestion",
            status="warn",
            title="Latest ingestion job",
            message="No ingestion jobs found for this scope.",
            fix="Ingest a document or trigger connector sync.",
        )

    status = _job_status_to_check_status(job.status)
    return _check(
        check_id="latest_ingestion",
        status=status,
        title="Latest ingestion job",
        message=f"Latest ingestion '{job.source_name}' is {job.status}.",
        details=f"source_type={job.source_type}",
    )


def _latest_reindex_check(db: Session, tenant_id: int, project_id: int | None) -> dict:
    query = select(ReindexJob).where(ReindexJob.tenant_id == tenant_id)
    if project_id is not None:
        query = query.where(ReindexJob.project_id == project_id)
    job = db.scalar(query.order_by(ReindexJob.created_at.desc()))
    if job is None:
        return _check(
            check_id="latest_reindex",
            status="warn",
            title="Latest re-index job",
            message="No re-index jobs found for this scope.",
            fix="Run a re-index when embedding settings change.",
        )

    status = _job_status_to_check_status(job.status)
    details = f"progress={job.sources_done}/{job.sources_total}"
    return _check(
        check_id="latest_reindex",
        status=status,
        title="Latest re-index job",
        message=f"Latest re-index job is {job.status}.",
        details=details,
    )


def _job_status_to_check_status(job_status: str) -> CheckStatus:
    normalized = (job_status or "").lower()
    if normalized in {"completed", "success"}:
        return "ok"
    if normalized in {"failed", "error"}:
        return "fail"
    return "warn"


def _context_graph_check(settings: Settings) -> dict:
    if not settings.rag_context_graph_enabled:
        return _check(
            check_id="context_graph",
            status="ok",
            title="Incident context graph",
            message="RAG_CONTEXT_GRAPH_ENABLED is off; chat uses vector retrieval only.",
            details="informational",
        )
    try:
        health = get_context_graph_store().health()
        if health.get("ok"):
            return _check(
                check_id="context_graph",
                status="ok",
                title="Incident context graph",
                message="Neo4j context graph is reachable.",
                details=str(health.get("backend")),
            )
        raise RuntimeError("context graph health returned not ok")
    except Exception as exc:
        return _check(
            check_id="context_graph",
            status="fail",
            title="Incident context graph",
            message="Context graph is enabled but unreachable. Chat falls back to vector retrieval.",
            fix="Start Neo4j or disable RAG_CONTEXT_GRAPH_ENABLED.",
            details=str(exc)[:200],
        )


def _local_kg_warning(settings: Settings) -> dict | None:
    if settings.llm_provider.lower() != "ollama" or not settings.rag_kg_enabled:
        return None
    return _check(
        check_id="kg_local_latency",
        status="warn",
        title="KG local latency",
        message="RAG_KG_ENABLED is on with Ollama; local responses may be significantly slower.",
        fix="Disable RAG_KG_ENABLED for faster local dev unless KG is required.",
    )


def _current_embedding_model(settings: Settings) -> str:
    field = _EMBEDDING_MODEL_FIELD.get(settings.embedding_provider.lower())
    if not field:
        return "unknown"
    return getattr(settings, field, "") or "unknown"


def _overall_status(checks: list[dict]) -> CheckStatus:
    statuses = {check["status"] for check in checks}
    if "fail" in statuses:
        return "fail"
    if "warn" in statuses:
        return "warn"
    return "ok"


def _check(
    check_id: str,
    status: CheckStatus,
    title: str,
    message: str,
    fix: str | None = None,
    details: str | None = None,
) -> dict:
    payload = {
        "id": check_id,
        "status": status,
        "title": title,
        "message": message,
    }
    if fix:
        payload["fix"] = fix
    if details:
        payload["details"] = details
    return payload
