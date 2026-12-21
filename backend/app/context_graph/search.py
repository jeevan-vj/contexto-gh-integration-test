"""Tenant-safe incident context-graph expansion."""

from __future__ import annotations

from datetime import datetime
from time import perf_counter
from typing import Any

from app.config import Settings, get_settings
from app.context_graph.models import extract_github_refs, extract_issue_keys, query_match_tokens
from app.context_graph.store import get_context_graph_store
from app.logging import get_logger
from app.vectordb.client import get_qdrant_client

logger = get_logger(__name__)


def search_incident_context(
    *,
    query: str,
    tenant_id: int,
    project_id: int | None = None,
    allowed_project_ids: list[int] | None = None,
    seed_chunk_ids: list[str] | None = None,
    seed_issue_keys: list[str] | None = None,
    as_of: datetime | None = None,
    limit: int = 8,
    settings: Settings | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Expand incident seeds through the context graph and resolve Qdrant chunks.

    Returns (chunks, metrics). Chunks use the vector-search shape: id/score/payload.
    On graph failure the chunk list is empty and metrics.degraded is True.
    """
    settings = settings or get_settings()
    metrics = {
        "used": False,
        "result_count": 0,
        "latency_ms": 0,
        "degraded": False,
    }
    if not settings.rag_context_graph_enabled:
        return [], metrics

    started = perf_counter()
    query_keys = list(dict.fromkeys([*extract_issue_keys(query), *extract_github_refs(query)]))
    issue_keys = list(dict.fromkeys([*(seed_issue_keys or []), *query_keys]))
    chunk_ids = [str(item) for item in (seed_chunk_ids or []) if item]

    try:
        store = get_context_graph_store()
        if not query_keys:
            tokens = query_match_tokens(query)
            if len(tokens) >= 2:
                try:
                    matched = store.match_issue_keys(
                        tenant_id=tenant_id,
                        project_id=project_id,
                        tokens=tokens,
                        as_of=as_of,
                        allowed_project_ids=allowed_project_ids,
                    )
                except Exception as exc:
                    logger.warning("context_graph_text_seed_failed", error=str(exc))
                    matched = []
                for key in matched:
                    if key not in issue_keys:
                        issue_keys.append(key)
        if not issue_keys and not chunk_ids:
            metrics["latency_ms"] = int((perf_counter() - started) * 1000)
            return [], metrics
        hits = store.traverse_evidence(
            tenant_id=tenant_id,
            project_id=project_id,
            seed_issue_keys=issue_keys,
            seed_chunk_ids=chunk_ids,
            as_of=as_of,
            max_hops=settings.context_graph_max_hops,
            limit=max(limit, 1),
            allowed_project_ids=allowed_project_ids,
        )
        resolved = _fetch_chunks_by_ids(
            [hit.chunk_id for hit in hits],
            tenant_id=tenant_id,
            project_id=project_id,
            allowed_project_ids=allowed_project_ids,
            settings=settings,
            hits=hits,
        )
        metrics["used"] = True
        metrics["result_count"] = len(resolved)
        metrics["latency_ms"] = int((perf_counter() - started) * 1000)
        return resolved, metrics
    except Exception as exc:
        logger.warning(
            "context_graph_search_failed",
            tenant_id=tenant_id,
            project_id=project_id,
            error=str(exc),
        )
        metrics["degraded"] = True
        metrics["latency_ms"] = int((perf_counter() - started) * 1000)
        return [], metrics


def _fetch_chunks_by_ids(
    chunk_ids: list[str],
    *,
    tenant_id: int,
    project_id: int | None,
    allowed_project_ids: list[int] | None,
    settings: Settings,
    hits: list[Any],
) -> list[dict[str, Any]]:
    if not chunk_ids:
        return []
    hop_by_id = {hit.chunk_id: hit for hit in hits}
    client = get_qdrant_client()
    try:
        records = client.retrieve(
            collection_name=settings.qdrant_collection,
            ids=chunk_ids,
            with_payload=True,
            with_vectors=False,
        )
    except Exception as exc:
        logger.warning("context_graph_fetch_chunks_failed", error=str(exc))
        return []

    must_tenant = str(tenant_id)
    must_project = str(project_id) if project_id is not None else None
    allowed_projects = {str(project) for project in allowed_project_ids} if allowed_project_ids is not None else None
    result: list[dict[str, Any]] = []
    for rec in records:
        payload = rec.payload or {}
        if str(payload.get("tenant_id")) != must_tenant:
            continue
        if must_project is not None and str(payload.get("project_id")) != must_project:
            continue
        if allowed_projects is not None and str(payload.get("project_id")) not in allowed_projects:
            continue
        hit = hop_by_id.get(str(rec.id))
        hops = hit.hops if hit else 1
        current = hit.current if hit else True
        path = list(hit.path_rel_types) if hit else []
        approved = (hit.authority == "human_approved") if hit else False
        score = 0.82 - (0.04 * max(hops - 1, 0))
        if current:
            score += 0.04
        if approved:
            score += 0.08
        if "RESOLVED_BY" in path:
            score += 0.12
        result.append(
            {
                "id": str(rec.id),
                "score": round(score, 4),
                "payload": payload,
                "context_graph": {
                    "hops": hops,
                    "current": current,
                    "authority": hit.authority if hit else "connector",
                    "path_rel_types": path,
                    "root_causes": list(hit.root_causes) if hit else [],
                    "actions": list(hit.actions) if hit else [],
                    "verification": hit.verification if hit else None,
                },
            }
        )
    result.sort(key=lambda item: item["score"], reverse=True)
    return result


def resolution_display(chunks: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Approved fact strings from graph hits, for the chat done payload."""
    causes: list[str] = []
    actions: list[str] = []
    verification = ""
    for chunk in chunks or []:
        graph = chunk.get("context_graph") or {}
        if not isinstance(graph, dict):
            continue
        if not causes:
            causes = [str(item) for item in (graph.get("root_causes") or []) if str(item).strip()]
        if not actions:
            actions = [str(item) for item in (graph.get("actions") or []) if str(item).strip()]
        if not verification:
            verification = str(graph.get("verification") or "").strip()
    payload: dict[str, Any] = {}
    if causes:
        payload["context_graph_root_causes"] = causes
    if actions:
        payload["context_graph_actions"] = actions
    if verification:
        payload["context_graph_verification"] = verification
    return payload
