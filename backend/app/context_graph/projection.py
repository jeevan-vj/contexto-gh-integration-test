"""Deterministic projection of Jira issues and approved incident resolutions."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.context_graph.models import (
    AUTHORITY_APPROVED,
    AUTHORITY_CONNECTOR,
    BODY_LINKED_SOURCE_TYPES,
    SUPPORTED_SOURCE_TYPES,
    GraphEdge,
    GraphNode,
    ProjectSource,
    action_node_id,
    automation_run_node_id,
    chunk_search_blobs,
    evidence_chunk_node_id,
    extract_github_refs,
    extract_issue_keys,
    incident_node_id,
    linked_issue_keys,
    project_node_id,
    pull_request_node_id,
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


def _resolution_items(meta: dict[str, Any], mode_summary: dict[str, Any], *keys: str) -> list[Any]:
    """Approved resolution lists on the chunk win over the mode template."""
    for source in (meta, mode_summary):
        if not isinstance(source, dict):
            continue
        for key in keys:
            value = source.get(key)
            if isinstance(value, list) and value:
                return value
    return []


def _first_metadata(chunks: list[dict[str, Any]]) -> dict[str, Any]:
    for chunk in chunks:
        payload = chunk.get("payload") or {}
        meta = payload.get("metadata") or chunk.get("metadata") or {}
        if meta:
            return dict(meta)
        if payload:
            return dict(payload)
    return {}


def _verification_summary(verification: dict[str, Any]) -> str:
    summary = verification.get("summary")
    if isinstance(summary, str) and summary.strip():
        return summary.strip()[:500]
    passed = verification.get("passed")
    if passed is True:
        return "passed"
    if passed is False:
        return "failed"
    return str(verification)[:500]


def _chunk_id(chunk: dict[str, Any]) -> str:
    return str(chunk.get("id") or (chunk.get("payload") or {}).get("id") or "")


def project_source(store: ContextGraphStore, source: ProjectSource) -> dict[str, Any]:
    if source.source_type == "resolved_incident":
        return _project_resolved_incident(store, source)
    if source.source_type == "github_pr":
        return _project_github_pr(store, source)
    if source.source_type in {"jira_issue", "github_issue"}:
        return _project_incident(store, source)
    if source.source_type in BODY_LINKED_SOURCE_TYPES:
        keys = linked_issue_keys(source.source_name, source.chunks, source.extra)
        if not keys:
            return {"status": "skipped", "reason": "missing_issue_key"}
        last: dict[str, Any] = {"status": "skipped", "reason": "missing_issue_key"}
        for issue_key in keys:
            last = _project_incident(store, source, issue_key=issue_key)
        last = dict(last)
        last["issue_keys"] = keys
        return last
    logger.info(
        "context_graph_projection_skipped",
        source_type=source.source_type,
        source_name=source.source_name,
    )
    return {"status": "skipped", "reason": "unsupported_source_type"}


_INCIDENT_IDENTITY_FIELDS = (
    "source_name",
    "source_type",
    "status",
    "provider",
    "repo",
    "connector_instance_id",
)
_SEARCH_TEXT_CAP = 1600


def _search_text(source: ProjectSource, issue_key: str) -> str:
    parts = [issue_key, source.source_name, *chunk_search_blobs(source.chunks)]
    return " ".join(part for part in parts if part).lower()[:800]


def _merge_search_text(existing: str, incoming: str) -> str:
    parts: list[str] = []
    for part in (existing, incoming):
        text = (part or "").strip()
        if text and text not in parts:
            parts.append(text)
    return " ".join(parts)[:_SEARCH_TEXT_CAP]


def _infer_file_path(meta: dict[str, Any]) -> str | None:
    for key in ("file_path", "path"):
        value = meta.get(key)
        if value:
            return str(value)
    name = str(meta.get("source_name") or "")
    leaf = name.rsplit("/", 1)[-1]
    if "." in leaf:
        return name
    return None


def _resolve_issue_key(source: ProjectSource, meta: dict[str, Any]) -> str:
    extra = source.extra
    key = str(extra.get("issue_key") or meta.get("issue_key") or "").strip()
    if key:
        return key
    repo = extra.get("repo") or meta.get("repo")
    number = extra.get("issue_number") or extra.get("pr_number") or meta.get("issue_number") or meta.get("pr_number")
    if repo and number:
        return f"{repo}#{number}"
    refs = extract_github_refs(source.source_name)
    if refs:
        return refs[0]
    keys = extract_issue_keys(source.source_name)
    return keys[0] if keys else ""


def _project_incident(
    store: ContextGraphStore,
    source: ProjectSource,
    issue_key: str | None = None,
) -> dict[str, Any]:
    meta = _first_metadata(source.chunks)
    extra = source.extra
    issue_key = issue_key or _resolve_issue_key(source, meta)
    if not issue_key:
        return {"status": "skipped", "reason": "missing_issue_key"}
    status = str(extra.get("status") or meta.get("status") or "").strip()
    observed_at = source.observed_at or _now()
    authority = AUTHORITY_CONNECTOR
    tenant_id = source.tenant_id
    project_id = source.project_id
    default_provider = {
        "jira_issue": "jira",
        "github_issue": "github",
        "document": "document",
    }.get(source.source_type, source.source_type)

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
            "provider": extra.get("provider") or meta.get("provider") or default_provider,
            "connector_instance_id": extra.get("connector_instance_id") or meta.get("connector_instance_id"),
            "repo": extra.get("repo") or meta.get("repo"),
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
    search_text = _search_text(source, issue_key)
    if existing and existing.properties.get("search_text"):
        search_text = _merge_search_text(str(existing.properties["search_text"]), search_text)
    incident_props: dict[str, Any] = {
        **base,
        "issue_key": issue_key,
        "status": status,
        "search_text": search_text,
    }
    if existing and source.source_type in BODY_LINKED_SOURCE_TYPES:
        for field in _INCIDENT_IDENTITY_FIELDS:
            kept = existing.properties.get(field)
            if kept:
                incident_props[field] = kept
    store.merge_node(GraphNode(inc_id, ("Incident",), incident_props))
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
        "context_graph_incident_projected",
        tenant_id=tenant_id,
        project_id=project_id,
        issue_key=issue_key,
        source_type=source.source_type,
        source_name=source.source_name,
        chunks=chunk_count,
    )
    return {"status": "completed", "issue_key": issue_key, "chunks": chunk_count}


def _project_github_pr(store: ContextGraphStore, source: ProjectSource) -> dict[str, Any]:
    meta = _first_metadata(source.chunks)
    extra = source.extra
    repo = str(extra.get("repo") or meta.get("repo") or "").strip()
    pr_number = extra.get("pr_number") or meta.get("pr_number")
    issue_key = _resolve_issue_key(source, meta)
    if not repo or pr_number is None:
        refs = extract_github_refs(source.source_name)
        if refs and "#" in refs[0]:
            repo, pr_number = refs[0].rsplit("#", 1)
    if not repo or pr_number is None:
        return {"status": "skipped", "reason": "missing_pr_identity"}

    observed_at = source.observed_at or _now()
    authority = AUTHORITY_CONNECTOR
    tenant_id = source.tenant_id
    project_id = source.project_id
    proj_id = project_node_id(tenant_id, project_id)
    pr_id = pull_request_node_id(tenant_id, project_id, repo, pr_number)
    base = _scope_props(
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=source.source_name,
        source_type=source.source_type,
        observed_at=observed_at,
        authority=authority,
        extra={"provider": extra.get("provider") or meta.get("provider") or "github", "repo": repo, "pr_number": pr_number},
    )
    store.merge_node(GraphNode(proj_id, ("Project",), {**base, "name": f"project-{project_id}"}))
    store.merge_node(
        GraphNode(
            pr_id,
            ("PullRequest",),
            {**base, "repo": repo, "pr_number": int(pr_number), "issue_key": issue_key or f"{repo}#{pr_number}"},
        )
    )
    if issue_key:
        inc_id = incident_node_id(tenant_id, project_id, issue_key)
        store.merge_node(GraphNode(inc_id, ("Incident",), {**base, "issue_key": issue_key, "source_type": "github_issue"}))
        store.merge_edge(
            _edge(inc_id, proj_id, "BELONGS_TO", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )
        store.merge_edge(
            _edge(pr_id, inc_id, "DERIVED_FROM", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )

    linked = _attach_evidence(
        store,
        source,
        parent_ids=[pr_id] + ([incident_node_id(tenant_id, project_id, issue_key)] if issue_key else []),
        base=base,
        issue_key=issue_key or f"{repo}#{pr_number}",
        observed_at=observed_at,
        authority=authority,
    )
    return {"status": "completed", "issue_key": issue_key or f"{repo}#{pr_number}", "chunks": linked}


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

    for index, cause in enumerate(_resolution_items(meta, mode_summary, "root_causes")):
        title = cause.get("title") if isinstance(cause, dict) else str(cause)
        cause_id = root_cause_node_id(tenant_id, resolution_id, index)
        store.merge_node(GraphNode(cause_id, ("RootCause",), {**base, "title": title, "ordinal": index}))
        store.merge_edge(
            _edge(res_id, cause_id, "HAS_ROOT_CAUSE", tenant_id=tenant_id, project_id=project_id, observed_at=observed_at, authority=authority)
        )

    actions = _resolution_items(meta, mode_summary, "fix_steps", "actions")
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
                {**base, "verified": bool(verification.get("passed", True)), "summary": _verification_summary(verification)},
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

    linked_ids = _attach_evidence(
        store,
        source,
        parent_ids=[res_id, inc_id],
        base=base,
        issue_key=issue_key,
        observed_at=observed_at,
        authority=authority,
        extra_ids=evidence_ids,
    )

    logger.info(
        "context_graph_resolution_projected",
        tenant_id=tenant_id,
        project_id=project_id,
        issue_key=issue_key,
        resolution_id=resolution_id,
        evidence=linked_ids,
    )
    return {
        "status": "completed",
        "issue_key": issue_key,
        "resolution_id": resolution_id,
        "chunks": linked_ids,
    }


def _chunk_ids_from_source(source: ProjectSource) -> list[str]:
    return [point_id for point_id in (_chunk_id(chunk) for chunk in source.chunks) if point_id]


def _attach_evidence(
    store: ContextGraphStore,
    source: ProjectSource,
    *,
    parent_ids: list[str],
    base: dict[str, Any],
    issue_key: str,
    observed_at: datetime,
    authority: str,
    extra_ids: list[str] | None = None,
) -> int:
    meta = _first_metadata(source.chunks)
    extra = source.extra
    citations = extra.get("citations") or meta.get("citations") or []
    citation_by_id: dict[str, dict[str, Any]] = {}
    for citation in citations:
        if isinstance(citation, dict) and citation.get("id"):
            citation_by_id[str(citation["id"])] = citation
    linked_ids = list(dict.fromkeys([*_chunk_ids_from_source(source), *(extra_ids or []), *citation_by_id.keys()]))
    for point_id in linked_ids:
        citation = citation_by_id.get(point_id) or {}
        file_path = _infer_file_path(citation) or _infer_file_path(meta) or _infer_file_path(extra)
        ev_props = {**base, "chunk_id": point_id, "issue_key": issue_key}
        if file_path:
            ev_props["file_path"] = file_path
        if citation.get("source_type"):
            ev_props["evidence_source_type"] = citation["source_type"]
        ev_id = evidence_chunk_node_id(point_id)
        store.merge_node(GraphNode(ev_id, ("EvidenceChunk",), ev_props))
        for parent_id in parent_ids:
            store.merge_edge(
                _edge(
                    parent_id,
                    ev_id,
                    "SUPPORTED_BY",
                    tenant_id=source.tenant_id,
                    project_id=source.project_id,
                    observed_at=observed_at,
                    authority=authority,
                )
            )
    return len(linked_ids)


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
        from app.background.tasks.context_graph import project_context_graph_source  # noqa: PLC0415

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


def close_or_detach_context_graph_source(
    *,
    tenant_id: int,
    project_id: int,
    source_name: str,
    source_type: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.rag_context_graph_enabled:
        return {"status": "skipped", "reason": "disabled"}
    try:
        store = get_context_graph_store()
        closed = store.close_source_facts(
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=source_name,
            source_type=source_type,
        )
        return {"status": "completed", "closed": closed}
    except Exception as exc:
        logger.warning(
            "context_graph_close_source_failed",
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=source_name,
            source_type=source_type,
            error=str(exc),
        )
        return {"status": "degraded", "error": str(exc)}


def project_context_graph_source_sync(
    *,
    tenant_id: int,
    project_id: int,
    source_name: str,
    source_type: str,
) -> dict[str, Any]:
    from app.vectordb.search import search_chunks_by_source  # noqa: PLC0415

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
    from sqlalchemy import select  # noqa: PLC0415

    from app.models.db import IncidentResolution, SessionLocal  # noqa: PLC0415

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
