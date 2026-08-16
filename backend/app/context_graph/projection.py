"""Deterministic projection of Jira issues and approved incident resolutions."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.context_graph.models import (
    AUTHORITY_APPROVED,
    AUTHORITY_CONNECTOR,
    SUPPORTED_SOURCE_TYPES,
    GraphEdge,
    GraphNode,
    ProjectSource,
    action_node_id,
    automation_run_node_id,
    evidence_chunk_node_id,
    incident_node_id,
    project_node_id,
    resolution_node_id,
    root_cause_node_id,
    status_fact_node_id,
    verification_node_id,
)
from app.context_graph.store import ContextGraphStore, get_context_graph_store
from app.logging import get_logger

logger = get_logger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str:
    current = value or _now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current.isoformat()


def _scope_props(
    *,
    tenant_id: int,
    project_id: int,
    source_name: str,
    source_type: str,
    observed_at: datetime | None,
    authority: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    observed = _iso(observed_at)
    props = {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "source_name": source_name,
        "source_type": source_type,
        "observed_at": observed,
        "valid_from": observed,
        "valid_to": None,
        "tx_from": observed,
        "authority": authority,
    }
    if extra:
        props.update(extra)
    return props


def _edge(
    source_id: str,
    target_id: str,
    rel_type: str,
    *,
    tenant_id: int,
    project_id: int,
    observed_at: datetime | None,
    authority: str,
) -> GraphEdge:
    observed = _iso(observed_at)
    return GraphEdge(
        source_id=source_id,
        target_id=target_id,
        rel_type=rel_type,
        properties={
            "tenant_id": tenant_id,
            "project_id": project_id,
            "observed_at": observed,
            "valid_from": observed,
            "valid_to": None,
            "tx_from": observed,
            "authority": authority,
        },
    )


def _first_metadata(chunks: list[dict[str, Any]]) -> dict[str, Any]:
    for chunk in chunks:
        payload = chunk.get("payload") or {}
        meta = payload.get("metadata") or chunk.get("metadata") or {}
        if meta:
            return dict(meta)
        if payload:
            return dict(payload)
    return {}


def _chunk_id(chunk: dict[str, Any]) -> str:
    return str(chunk.get("id") or (chunk.get("payload") or {}).get("id") or "")


def project_source(store: ContextGraphStore, source: ProjectSource) -> dict[str, Any]:
    if source.source_type not in SUPPORTED_SOURCE_TYPES:
        logger.info(
            "context_graph_projection_skipped",
            source_type=source.source_type,
            source_name=source.source_name,
        )
        return {"status": "skipped", "reason": "unsupported_source_type"}
    if source.source_type == "jira_issue":
        return _project_jira_issue(store, source)
    return _project_resolved_incident(store, source)


def _project_jira_issue(store: ContextGraphStore, source: ProjectSource) -> dict[str, Any]:
    meta = _first_metadata(source.chunks)
    extra = source.extra
    issue_key = str(extra.get("issue_key") or meta.get("issue_key") or "").strip()
    if not issue_key:
        return {"status": "skipped", "reason": "missing_issue_key"}
    status = str(extra.get("status") or meta.get("status") or "").strip()
    observed_at = source.observed_at or _now()
    authority = AUTHORITY_CONNECTOR
    tenant_id = source.tenant_id
    project_id = source.project_id

    proj_id = project_node_id(tenant_id, project_id)
    inc_id = incident_node_id(tenant_id, project_id, issue_key)
    base = _scope_props(
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=source.source_name,
        source_type=source.source_type,
        observed_at=observed_at,
        authority=authority,
        extra={
            "provider": extra.get("provider") or meta.get("provider") or "jira",
            "connector_instance_id": extra.get("connector_instance_id") or meta.get("connector_instance_id"),
        },
    )

    store.merge_node(
        GraphNode(
            proj_id,
            ("Project",),
            {**base, "name": f"project-{project_id}"},
        )
    )
    existing = store.get_node(inc_id)
    previous_status = str((existing.properties.get("status") if existing else "") or "")
    store.merge_node(
        GraphNode(
            inc_id,
            ("Incident",),
            {**base, "issue_key": issue_key, "status": status},
        )
    )
    store.merge_edge(
        _edge(inc_id, proj_id, "BELONGS_TO", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
    )

    if status:
        if previous_status and previous_status != status:
            store.close_open_facts(parent_id=inc_id, fact_type="status", closed_at=observed_at)
        fact_id = status_fact_node_id(tenant_id, project_id, issue_key, status)
        store.merge_node(
            GraphNode(
                fact_id,
                ("Fact",),
                {
                    **base,
                    "fact_type": "status",
                    "value": status,
                    "issue_key": issue_key,
                },
            )
        )
        store.merge_edge(
            _edge(inc_id, fact_id, "HAS_FACT", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )

    chunk_count = 0
    for chunk in source.chunks:
        point_id = _chunk_id(chunk)
        if not point_id:
            continue
        ev_id = evidence_chunk_node_id(point_id)
        store.merge_node(
            GraphNode(
                ev_id,
                ("EvidenceChunk",),
                {**base, "chunk_id": point_id, "issue_key": issue_key},
            )
        )
        store.merge_edge(
            _edge(inc_id, ev_id, "SUPPORTED_BY", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )
        store.merge_edge(
            _edge(ev_id, inc_id, "DERIVED_FROM", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )
        chunk_count += 1

    logger.info(
        "context_graph_jira_projected",
        tenant_id=tenant_id,
        project_id=project_id,
        issue_key=issue_key,
        source_name=source.source_name,
        chunks=chunk_count,
    )
    return {"status": "completed", "issue_key": issue_key, "chunks": chunk_count}


def _project_resolved_incident(store: ContextGraphStore, source: ProjectSource) -> dict[str, Any]:
    meta = _first_metadata(source.chunks)
    extra = source.extra
    issue_key = str(extra.get("issue_key") or meta.get("issue_key") or "").strip()
    resolution_id = int(extra.get("incident_resolution_id") or meta.get("incident_resolution_id") or 0)
    if not issue_key or not resolution_id:
        return {"status": "skipped", "reason": "missing_resolution_identity"}

    observed_at = source.observed_at or _now()
    authority = AUTHORITY_APPROVED
    tenant_id = source.tenant_id
    project_id = source.project_id
    run_id = int(extra.get("automation_run_id") or meta.get("automation_run_id") or 0)
    mode_summary = extra.get("mode_summary") or meta.get("mode_summary") or {}
    verification = extra.get("verification") or meta.get("verification") or {}
    evidence_ids = [str(item) for item in (extra.get("evidence_chunk_ids") or []) if item]

    proj_id = project_node_id(tenant_id, project_id)
    inc_id = incident_node_id(tenant_id, project_id, issue_key)
    res_id = resolution_node_id(tenant_id, resolution_id)
    base = _scope_props(
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=source.source_name,
        source_type=source.source_type,
        observed_at=observed_at,
        authority=authority,
        extra={"incident_resolution_id": resolution_id, "issue_key": issue_key},
    )

    store.merge_node(GraphNode(proj_id, ("Project",), {**base, "name": f"project-{project_id}"}))
    store.merge_node(GraphNode(inc_id, ("Incident",), {**base, "issue_key": issue_key, "source_type": "jira_issue"}))
    store.merge_node(GraphNode(res_id, ("IncidentResolution",), {**base, "resolution_id": resolution_id}))
    store.merge_edge(
        _edge(inc_id, proj_id, "BELONGS_TO", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
    )
    store.merge_edge(
        _edge(inc_id, res_id, "RESOLVED_BY", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
    )

    for index, cause in enumerate(mode_summary.get("root_causes") or []):
        title = cause.get("title") if isinstance(cause, dict) else str(cause)
        cause_id = root_cause_node_id(tenant_id, resolution_id, index)
        store.merge_node(GraphNode(cause_id, ("RootCause",), {**base, "title": title, "ordinal": index}))
        store.merge_edge(
            _edge(res_id, cause_id, "HAS_ROOT_CAUSE", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )

    actions = mode_summary.get("fix_steps") or mode_summary.get("actions") or []
    for index, action in enumerate(actions):
        title = action.get("title") if isinstance(action, dict) else str(action)
        act_id = action_node_id(tenant_id, resolution_id, index)
        store.merge_node(GraphNode(act_id, ("ResolutionAction",), {**base, "title": title, "ordinal": index}))
        store.merge_edge(
            _edge(res_id, act_id, "HAS_ACTION", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )

    if verification:
        ver_id = verification_node_id(tenant_id, resolution_id)
        store.merge_node(
            GraphNode(
                ver_id,
                ("Verification",),
                {**base, "verified": bool(verification.get("passed", True)), "summary": str(verification)[:500]},
            )
        )
        store.merge_edge(
            _edge(res_id, ver_id, "VERIFIED_BY", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )

    if run_id:
        run_node = automation_run_node_id(tenant_id, run_id)
        store.merge_node(GraphNode(run_node, ("AutomationRun",), {**base, "automation_run_id": run_id}))
        store.merge_edge(
            _edge(res_id, run_node, "DERIVED_FROM", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )

    linked_ids = list(dict.fromkeys([*_chunk_ids_from_source(source), *evidence_ids]))
    for point_id in linked_ids:
        ev_id = evidence_chunk_node_id(point_id)
        store.merge_node(GraphNode(ev_id, ("EvidenceChunk",), {**base, "chunk_id": point_id, "issue_key": issue_key}))
        store.merge_edge(
            _edge(res_id, ev_id, "SUPPORTED_BY", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )
        store.merge_edge(
            _edge(inc_id, ev_id, "SUPPORTED_BY", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )

    logger.info(
        "context_graph_resolution_projected",
        tenant_id=tenant_id,
        project_id=project_id,
        issue_key=issue_key,
        resolution_id=resolution_id,
        evidence=len(linked_ids),
    )
    return {
        "status": "completed",
        "issue_key": issue_key,
        "resolution_id": resolution_id,
        "chunks": len(linked_ids),
    }


def _chunk_ids_from_source(source: ProjectSource) -> list[str]:
    return [point_id for point_id in (_chunk_id(chunk) for chunk in source.chunks) if point_id]


def enqueue_context_graph_projection(
    *,
    tenant_id: int,
    project_id: int,
    source_name: str,
    source_type: str,
) -> None:
    settings = get_settings()
    if not settings.rag_context_graph_enabled:
        return
    if source_type not in SUPPORTED_SOURCE_TYPES:
        return
    try:
        from app.background.tasks.context_graph import project_context_graph_source

        if settings.use_celery:
            project_context_graph_source.delay(
                tenant_id=tenant_id,
                project_id=project_id,
                source_name=source_name,
                source_type=source_type,
            )
        else:
            project_context_graph_source_sync(
                tenant_id=tenant_id,
                project_id=project_id,
                source_name=source_name,
                source_type=source_type,
            )
    except Exception as exc:
        logger.warning(
            "context_graph_enqueue_failed",
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=source_name,
            source_type=source_type,
            error=str(exc),
        )


def project_context_graph_source_sync(
    *,
    tenant_id: int,
    project_id: int,
    source_name: str,
    source_type: str,
) -> dict[str, Any]:
    from app.vectordb.search import search_chunks_by_source

    if source_type not in SUPPORTED_SOURCE_TYPES:
        return {"status": "skipped", "reason": "unsupported_source_type"}

    chunks = search_chunks_by_source(
        tenant_id=tenant_id,
        source_name=source_name,
        source_type=source_type,
        project_id=project_id,
        limit=50,
    )
    extra: dict[str, Any] = {}
    if chunks:
        payload = chunks[0].get("payload") or {}
        extra = dict(payload.get("metadata") or {})
        extra.setdefault("issue_key", extra.get("issue_key") or payload.get("issue_key"))
    if source_type == "resolved_incident":
        extra.update(_resolution_extra_from_postgres(source_name, tenant_id))

    store = get_context_graph_store()
    result = project_source(
        store,
        ProjectSource(
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=source_name,
            source_type=source_type,
            chunks=chunks,
            extra=extra,
        ),
    )
    return result


def _resolution_extra_from_postgres(source_name: str, tenant_id: int) -> dict[str, Any]:
    from sqlalchemy import select

    from app.models.db import IncidentResolution, SessionLocal

    if not source_name.startswith("resolved_incident_"):
        return {}
    try:
        resolution_id = int(source_name.rsplit("_", 1)[-1])
    except ValueError:
        return {}
    db = SessionLocal()
    try:
        incident = db.scalar(
            select(IncidentResolution).where(
                IncidentResolution.id == resolution_id,
                IncidentResolution.tenant_id == tenant_id,
            )
        )
        if incident is None:
            return {}
        summary = incident.summary or {}
        return {
            "incident_resolution_id": incident.id,
            "automation_run_id": incident.automation_run_id,
            "issue_key": incident.external_issue_key or summary.get("issue_key"),
            "mode_summary": summary.get("mode_summary") or {},
            "verification": summary.get("verification") or {},
            "evidence_chunk_ids": summary.get("evidence_chunk_ids") or [],
            "citations": summary.get("citations") or [],
        }
    finally:
        db.close()
