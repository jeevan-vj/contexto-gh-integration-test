"""Rebuild the derived context graph from canonical Postgres + Qdrant stores."""

from __future__ import annotations

from typing import Any

from qdrant_client.http import models as qm
from sqlalchemy import select

from app.config import get_settings
from app.context_graph.models import ProjectSource, should_project_source
from app.context_graph.projection import project_source
from app.context_graph.store import get_context_graph_store
from app.logging import get_logger
from app.models.db import IncidentResolution, SessionLocal
from app.vectordb.client import get_qdrant_client
from app.vectordb.search import search_chunks_by_source

logger = get_logger(__name__)


def rebuild_context_graph(*, tenant_id: int | None = None) -> dict[str, Any]:
    """Clear Contexto-managed labels and reproject canonical incident sources."""
    store = get_context_graph_store()
    deleted = store.clear_contexto_nodes(tenant_id=tenant_id)
    store.initialize_schema()

    source_count = _reproject_qdrant_sources(store, tenant_id=tenant_id)
    resolution_count = _reproject_resolutions(store, tenant_id=tenant_id)
    logger.info(
        "context_graph_rebuilt",
        tenant_id=tenant_id,
        deleted=deleted,
        qdrant_sources=source_count,
        resolutions=resolution_count,
    )
    return {
        "deleted": deleted,
        "jira_sources": source_count,
        "qdrant_sources": source_count,
        "resolutions": resolution_count,
    }


def _reproject_qdrant_sources(store, *, tenant_id: int | None) -> int:
    settings = get_settings()
    client = get_qdrant_client()
    source_types = ("jira_issue", "github_issue", "github_pr", "document")
    grouped: dict[tuple[int, int, str, str], list[dict[str, Any]]] = {}
    for source_type in source_types:
        must = [qm.FieldCondition(key="source_type", match=qm.MatchValue(value=source_type))]
        if tenant_id is not None:
            must.append(qm.FieldCondition(key="tenant_id", match=qm.MatchValue(value=str(tenant_id))))
        offset = None
        while True:
            points, offset = client.scroll(
                collection_name=settings.qdrant_collection,
                scroll_filter=qm.Filter(must=must),
                limit=100,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            for point in points:
                payload = point.payload or {}
                tid = int(payload.get("tenant_id") or 0)
                pid = int(payload.get("project_id") or 0)
                source_name = str(payload.get("source_name") or "")
                if not source_name:
                    continue
                chunks = [{"id": str(point.id), "payload": payload}]
                if not should_project_source(source_type, source_name, chunks):
                    continue
                grouped.setdefault((tid, pid, source_name, source_type), []).append(chunks[0])
            if offset is None:
                break

    for (tid, pid, source_name, source_type), chunks in grouped.items():
        meta = (chunks[0].get("payload") or {}).get("metadata") or {}
        project_source(
            store,
            ProjectSource(
                tenant_id=tid,
                project_id=pid,
                source_name=source_name,
                source_type=source_type,
                chunks=chunks,
                extra=dict(meta),
            ),
        )
    return len(grouped)


def _reproject_resolutions(store, *, tenant_id: int | None) -> int:
    db = SessionLocal()
    try:
        stmt = select(IncidentResolution)
        if tenant_id is not None:
            stmt = stmt.where(IncidentResolution.tenant_id == tenant_id)
        rows = list(db.scalars(stmt).all())
    finally:
        db.close()

    count = 0
    for incident in rows:
        source_name = f"resolved_incident_{incident.id}"
        project_id = incident.project_id or 0
        chunks = search_chunks_by_source(
            tenant_id=incident.tenant_id,
            source_name=source_name,
            source_type="resolved_incident",
            project_id=project_id or None,
            limit=20,
        )
        summary = incident.summary or {}
        project_source(
            store,
            ProjectSource(
                tenant_id=incident.tenant_id,
                project_id=project_id,
                source_name=source_name,
                source_type="resolved_incident",
                chunks=chunks,
                extra={
                    "incident_resolution_id": incident.id,
                    "automation_run_id": incident.automation_run_id,
                    "issue_key": incident.external_issue_key or summary.get("issue_key"),
                    "mode_summary": summary.get("mode_summary") or {},
                    "verification": summary.get("verification") or {},
                    "evidence_chunk_ids": summary.get("evidence_chunk_ids") or [],
                    "citations": summary.get("citations") or [],
                },
            ),
        )
        count += 1
    return count
