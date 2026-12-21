"""Qdrant search helpers with tenant isolation and optional activity filters."""

from __future__ import annotations

import time
from datetime import datetime

from qdrant_client.http import models as qm

from app.config import get_settings
from app.logging import get_logger
from app.vectordb.client import get_qdrant_client

logger = get_logger(__name__)


def _to_unix_ts(value: datetime | int | float | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if value.tzinfo is None:
        from datetime import UTC  # noqa: PLC0415

        value = value.replace(tzinfo=UTC)
    return int(value.timestamp())


def _build_tenant_filter(
    *,
    tenant_id: int | None = None,
    tenant_ids: list[int] | None = None,
    project_id: int | None = None,
    project_ids: list[int] | None = None,
    updated_after: datetime | int | float | None = None,
    updated_before: datetime | int | float | None = None,
    actor_ids: list[str] | None = None,
    actor_logins: list[str] | None = None,
    assignee_ids: list[str] | None = None,
    assignee_logins: list[str] | None = None,
    source_types: list[str] | None = None,
    exclude_source_types: list[str] | None = None,
    task_id: int | None = None,
) -> qm.Filter:
    """Build a Qdrant filter that always constrains to one or more authorized tenants."""
    ids: list[int] = []
    if tenant_ids is not None:
        ids = [int(t) for t in tenant_ids]
    elif tenant_id is not None:
        ids = [int(tenant_id)]

    if not ids:
        raise ValueError("tenant_id or non-empty tenant_ids is required for vector search")

    must_conditions: list[qm.FieldCondition | qm.Filter] = []
    if len(ids) == 1:
        must_conditions.append(
            qm.FieldCondition(key="tenant_id", match=qm.MatchValue(value=str(ids[0])))
        )
    else:
        must_conditions.append(
            qm.FieldCondition(
                key="tenant_id",
                match=qm.MatchAny(any=[str(t) for t in ids]),
            )
        )

    if project_ids is not None:
        if len(project_ids) == 1:
            must_conditions.append(
                qm.FieldCondition(key="project_id", match=qm.MatchValue(value=str(project_ids[0])))
            )
        elif project_ids:
            must_conditions.append(
                qm.FieldCondition(
                    key="project_id",
                    match=qm.MatchAny(any=[str(project_id) for project_id in project_ids]),
                )
            )
        else:
            must_conditions.append(
                qm.FieldCondition(key="project_id", match=qm.MatchValue(value="__no_project_access__"))
            )
    elif project_id is not None:
        must_conditions.append(
            qm.FieldCondition(key="project_id", match=qm.MatchValue(value=str(project_id)))
        )

    after_ts = _to_unix_ts(updated_after)
    before_ts = _to_unix_ts(updated_before)
    if after_ts is not None or before_ts is not None:
        range_kwargs: dict[str, int] = {}
        if after_ts is not None:
            range_kwargs["gte"] = after_ts
        if before_ts is not None:
            range_kwargs["lte"] = before_ts
        must_conditions.append(
            qm.FieldCondition(key="source_updated_at", range=qm.Range(**range_kwargs))
        )

    if source_types:
        must_conditions.append(
            qm.FieldCondition(key="source_type", match=qm.MatchAny(any=list(source_types)))
        )

    if task_id is not None:
        must_conditions.append(
            qm.FieldCondition(key="task_id", match=qm.MatchValue(value=str(task_id)))
        )

    must_not_conditions: list[qm.FieldCondition] = []
    # Only the dedicated retrieval path validates current session membership.
    if task_id is None or source_types != ["conversation_memory"]:
        exclude_source_types = sorted({*(exclude_source_types or []), "conversation_memory"})
    if exclude_source_types:
        must_not_conditions.append(
            qm.FieldCondition(key="source_type", match=qm.MatchAny(any=list(exclude_source_types)))
        )

    # Actor match: any of the provided identity keys (OR across keys, AND with tenant/time).
    actor_should: list[qm.FieldCondition] = []
    if actor_ids:
        actor_should.append(
            qm.FieldCondition(key="actor_id", match=qm.MatchAny(any=[str(v) for v in actor_ids]))
        )
    if actor_logins:
        actor_should.append(
            qm.FieldCondition(
                key="actor_login", match=qm.MatchAny(any=[str(v) for v in actor_logins])
            )
        )
    if assignee_ids:
        actor_should.append(
            qm.FieldCondition(
                key="assignee_id", match=qm.MatchAny(any=[str(v) for v in assignee_ids])
            )
        )
    if assignee_logins:
        actor_should.append(
            qm.FieldCondition(
                key="assignee_login", match=qm.MatchAny(any=[str(v) for v in assignee_logins])
            )
        )
    if actor_should:
        must_conditions.append(
            qm.Filter(min_should=qm.MinShould(conditions=actor_should, min_count=1))
        )

    return qm.Filter(must=must_conditions, must_not=must_not_conditions or None)


def search_chunks(
    *,
    query_vector: list[float],
    tenant_id: int | None = None,
    tenant_ids: list[int] | None = None,
    project_id: int | None = None,
    project_ids: list[int] | None = None,
    limit: int | None = None,
    score_threshold: float | None = None,
    sparse_vector: qm.SparseVector | None = None,
    updated_after: datetime | int | float | None = None,
    updated_before: datetime | int | float | None = None,
    actor_ids: list[str] | None = None,
    actor_logins: list[str] | None = None,
    assignee_ids: list[str] | None = None,
    assignee_logins: list[str] | None = None,
    source_types: list[str] | None = None,
    exclude_source_types: list[str] | None = None,
    task_id: int | None = None,
) -> list[dict]:
    settings = get_settings()
    client = get_qdrant_client()

    if limit is None:
        limit = settings.rag_top_k
    if score_threshold is None:
        score_threshold = settings.rag_score_threshold

    query_filter = _build_tenant_filter(
        tenant_id=tenant_id,
        tenant_ids=tenant_ids,
        project_id=project_id,
        project_ids=project_ids,
        updated_after=updated_after,
        updated_before=updated_before,
        actor_ids=actor_ids,
        actor_logins=actor_logins,
        assignee_ids=assignee_ids,
        assignee_logins=assignee_logins,
        source_types=source_types,
        exclude_source_types=exclude_source_types,
        task_id=task_id,
    )
    hybrid = settings.rag_hybrid_search_enabled and sparse_vector is not None

    started_at = time.perf_counter()

    if hybrid:
        result = client.query_points(
            collection_name=settings.qdrant_collection,
            prefetch=[
                qm.Prefetch(
                    query=sparse_vector,
                    using="sparse",
                    limit=settings.rag_sparse_prefetch_limit,
                    filter=query_filter,
                ),
                qm.Prefetch(
                    query=query_vector,
                    using="dense",
                    limit=settings.rag_dense_prefetch_limit,
                    filter=query_filter,
                ),
            ],
            query=qm.FusionQuery(fusion=qm.Fusion.RRF),
            limit=limit,
            with_payload=True,
        )
    else:
        result = client.query_points(
            collection_name=settings.qdrant_collection,
            query=query_vector,
            query_filter=query_filter,
            limit=limit,
            score_threshold=score_threshold,
            with_payload=True,
        )

    elapsed_ms = int((time.perf_counter() - started_at) * 1000)

    items = [{"score": point.score, "id": str(point.id), "payload": point.payload or {}} for point in result.points]

    # Defense-in-depth: never return chunks outside the requested allow-list.
    allowed = {str(t) for t in (tenant_ids if tenant_ids is not None else [tenant_id])}
    items = [item for item in items if str((item.get("payload") or {}).get("tenant_id")) in allowed]
    if project_ids is not None:
        allowed_projects = {str(project) for project in project_ids}
        items = [
            item
            for item in items
            if str((item.get("payload") or {}).get("project_id")) in allowed_projects
        ]

    logger.info(
        "vector_search",
        tenant_id=tenant_id,
        tenant_ids=tenant_ids,
        project_id=project_id,
        limit=limit,
        score_threshold=score_threshold,
        result_count=len(items),
        top_score=items[0]["score"] if items else None,
        latency_ms=elapsed_ms,
        hybrid=hybrid,
        updated_after=_to_unix_ts(updated_after),
        updated_before=_to_unix_ts(updated_before),
    )
    return items


def scroll_activity_chunks(
    *,
    tenant_id: int,
    project_id: int | None = None,
    updated_after: datetime | int | float | None = None,
    updated_before: datetime | int | float | None = None,
    actor_ids: list[str] | None = None,
    actor_logins: list[str] | None = None,
    assignee_ids: list[str] | None = None,
    assignee_logins: list[str] | None = None,
    source_types: list[str] | None = None,
    limit: int = 200,
) -> list[dict]:
    """Scroll chunks matching an activity window + actor filters (no semantic query)."""
    settings = get_settings()
    client = get_qdrant_client()
    query_filter = _build_tenant_filter(
        tenant_id=tenant_id,
        project_id=project_id,
        updated_after=updated_after,
        updated_before=updated_before,
        actor_ids=actor_ids,
        actor_logins=actor_logins,
        assignee_ids=assignee_ids,
        assignee_logins=assignee_logins,
        source_types=source_types,
    )
    started_at = time.perf_counter()
    result, _next = client.scroll(
        collection_name=settings.qdrant_collection,
        scroll_filter=query_filter,
        limit=limit,
        with_payload=True,
        with_vectors=False,
    )
    elapsed_ms = int((time.perf_counter() - started_at) * 1000)
    items = [{"id": str(point.id), "payload": point.payload or {}, "score": 1.0} for point in result]
    items = [item for item in items if str((item.get("payload") or {}).get("tenant_id")) == str(tenant_id)]
    logger.info(
        "scroll_activity",
        tenant_id=tenant_id,
        project_id=project_id,
        result_count=len(items),
        latency_ms=elapsed_ms,
    )
    return items


def search_chunks_by_source(
    *,
    tenant_id: int,
    source_name: str,
    source_type: str | None = None,
    project_id: int | None = None,
    limit: int = 50,
) -> list[dict]:
    """Retrieve chunks filtered by source_name (and optionally source_type) using Qdrant scroll."""
    settings = get_settings()
    client = get_qdrant_client()

    must_conditions = [
        qm.FieldCondition(key="tenant_id", match=qm.MatchValue(value=str(tenant_id))),
        qm.FieldCondition(key="source_name", match=qm.MatchValue(value=source_name)),
    ]
    if source_type is not None:
        must_conditions.append(qm.FieldCondition(key="source_type", match=qm.MatchValue(value=source_type)))
    if project_id is not None:
        must_conditions.append(qm.FieldCondition(key="project_id", match=qm.MatchValue(value=str(project_id))))

    started_at = time.perf_counter()
    result, _next_offset = client.scroll(
        collection_name=settings.qdrant_collection,
        scroll_filter=qm.Filter(
            must=must_conditions,
            must_not=[qm.FieldCondition(key="source_type", match=qm.MatchValue(value="conversation_memory"))],
        ),
        limit=limit,
        with_payload=True,
        with_vectors=False,
    )
    elapsed_ms = int((time.perf_counter() - started_at) * 1000)

    items = [{"id": str(point.id), "payload": point.payload or {}} for point in result]
    logger.info(
        "scroll_by_source",
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=source_name,
        result_count=len(items),
        latency_ms=elapsed_ms,
    )
    return items
