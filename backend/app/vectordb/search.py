import time

from qdrant_client.http import models as qm

from app.config import get_settings
from app.logging import get_logger
from app.vectordb.client import get_qdrant_client


logger = get_logger(__name__)


def _build_tenant_filter(
    *,
    tenant_id: int | None = None,
    tenant_ids: list[int] | None = None,
    project_id: int | None = None,
) -> qm.Filter:
    """Build a Qdrant filter that always constrains to one or more authorized tenants."""
    ids: list[int] = []
    if tenant_ids is not None:
        ids = [int(t) for t in tenant_ids]
    elif tenant_id is not None:
        ids = [int(tenant_id)]

    if not ids:
        raise ValueError("tenant_id or non-empty tenant_ids is required for vector search")

    must_conditions: list[qm.FieldCondition] = []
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

    if project_id is not None:
        must_conditions.append(
            qm.FieldCondition(key="project_id", match=qm.MatchValue(value=str(project_id)))
        )

    return qm.Filter(must=must_conditions)


def search_chunks(
    *,
    query_vector: list[float],
    tenant_id: int | None = None,
    tenant_ids: list[int] | None = None,
    project_id: int | None = None,
    limit: int | None = None,
    score_threshold: float | None = None,
    sparse_vector: qm.SparseVector | None = None,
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
        scroll_filter=qm.Filter(must=must_conditions),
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
