"""Delete operations for Qdrant vector store."""

from qdrant_client.http import models as qm

from app.config import get_settings
from app.context_graph.projection import close_or_detach_context_graph_source
from app.logging import get_logger
from app.vectordb.client import get_qdrant_client

logger = get_logger(__name__)


def delete_chunks_by_source(
    *,
    tenant_id: int,
    project_id: int,
    source_name: str,
    source_type: str | None = None,
) -> int:
    """Delete all chunks for a given source_name (and optionally source_type).

    Call before upserting when re-syncing an item (issue, PR, wiki page, etc.)
    to avoid duplicate/stale content. Returns the number of points deleted.
    """
    settings = get_settings()
    client = get_qdrant_client()

    must_conditions = [
        qm.FieldCondition(key="tenant_id", match=qm.MatchValue(value=str(tenant_id))),
        qm.FieldCondition(key="project_id", match=qm.MatchValue(value=str(project_id))),
        qm.FieldCondition(key="source_name", match=qm.MatchValue(value=source_name)),
    ]
    if source_type is not None:
        must_conditions.append(
            qm.FieldCondition(key="source_type", match=qm.MatchValue(value=source_type))
        )

    selector = qm.FilterSelector(filter=qm.Filter(must=must_conditions))
    client.delete(
        collection_name=settings.qdrant_collection,
        points_selector=selector,
    )

    if source_type is not None:
        try:
            from app.kg.store import delete_kg_by_source  # noqa: PLC0415

            delete_kg_by_source(
                tenant_id=tenant_id,
                project_id=project_id,
                source_name=source_name,
                source_type=source_type,
            )
        except Exception as e:
            logger.warning("kg_delete_by_source_failed", error=str(e))

    try:
        close_or_detach_context_graph_source(
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=source_name,
            source_type=source_type,
        )
    except Exception as e:
        logger.warning("context_graph_close_by_source_failed", error=str(e))

    logger.info(
        "chunks_deleted_by_source",
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=source_name,
        source_type=source_type,
    )
    return 0  # Qdrant delete doesn't return count; caller can assume success


def delete_chunks_by_connector_instance(
    *,
    tenant_id: int,
    project_id: int | None,
    connector_instance_id: int,
) -> None:
    """Delete every chunk a connector instance indexed, matched on ``metadata.connector_instance_id``.

    ``project_id=None`` is a tenant-wide instance: its chunks are removed from every project of the tenant.
    Chunks indexed before the instance id was written to metadata are not matched.
    """
    settings = get_settings()
    client = get_qdrant_client()

    must_conditions = [
        qm.FieldCondition(key="tenant_id", match=qm.MatchValue(value=str(tenant_id))),
        qm.FieldCondition(key="metadata.connector_instance_id", match=qm.MatchValue(value=connector_instance_id)),
    ]
    if project_id is not None:
        must_conditions.append(qm.FieldCondition(key="project_id", match=qm.MatchValue(value=str(project_id))))

    client.delete(
        collection_name=settings.qdrant_collection,
        points_selector=qm.FilterSelector(filter=qm.Filter(must=must_conditions)),
        wait=True,
    )
    logger.info(
        "chunks_deleted_by_connector_instance",
        tenant_id=tenant_id,
        project_id=project_id,
        connector_instance_id=connector_instance_id,
    )


def delete_chunks_by_repo(
    *,
    tenant_id: int,
    project_id: int,
    repo: str,
    repo_provider: str | None = None,
) -> int:
    """Delete all source_code chunks for a given repo.

    Call before full repo sync to remove chunks from deleted/renamed files
    and ensure a clean re-index. With `repo_provider`, the same repo name on
    another provider is kept; points written before `repo_provider` still match.
    """
    settings = get_settings()
    client = get_qdrant_client()

    must_conditions = [
        qm.FieldCondition(key="tenant_id", match=qm.MatchValue(value=str(tenant_id))),
        qm.FieldCondition(key="project_id", match=qm.MatchValue(value=str(project_id))),
        qm.FieldCondition(key="source_type", match=qm.MatchValue(value="source_code")),
        qm.FieldCondition(key="repo", match=qm.MatchValue(value=repo)),
    ]
    should_conditions: list[qm.Condition] | None = None
    if repo_provider is not None:
        should_conditions = [
            qm.FieldCondition(key="repo_provider", match=qm.MatchValue(value=repo_provider)),
            qm.IsEmptyCondition(is_empty=qm.PayloadField(key="repo_provider")),
        ]

    selector = qm.FilterSelector(filter=qm.Filter(must=must_conditions, should=should_conditions))
    client.delete(
        collection_name=settings.qdrant_collection,
        points_selector=selector,
    )
    logger.info(
        "chunks_deleted_by_repo",
        tenant_id=tenant_id,
        project_id=project_id,
        repo=repo,
        repo_provider=repo_provider,
    )
    return 0
