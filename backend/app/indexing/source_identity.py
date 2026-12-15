"""Stable source identity (`source_key`) for vector points.

`source_name` stays the human-readable citation name. `source_key` is what point
IDs, stale-revision deletion and source deletion match on. Only repository-scoped
source code differs from `source_name`, so other source types keep their IDs.
"""

from __future__ import annotations

from qdrant_client.http import models as qm

from app.config import get_settings
from app.logging import get_logger
from app.vectordb.client import get_qdrant_client

logger = get_logger(__name__)

SOURCE_CODE = "source_code"
UNKNOWN_PROVIDER = "unknown"
GITHUB_PROVIDER = "github.com"
AZURE_DEVOPS_PROVIDER = "dev.azure.com"
# Paths may contain the separator; provider and repo must not, so the key stays injective.
SOURCE_KEY_SEPARATOR = "|"


def validate_source_key_component(field: str, value: str | None) -> None:
    if value and SOURCE_KEY_SEPARATOR in value:
        raise ValueError(f"{field} must not contain '{SOURCE_KEY_SEPARATOR}'")


def build_source_key(
    *,
    source_type: str,
    source_name: str,
    repo: str | None = None,
    repo_provider: str | None = None,
) -> str:
    if source_type != SOURCE_CODE or not repo:
        return source_name
    validate_source_key_component("repo_name", repo)
    validate_source_key_component("repo_provider", repo_provider)
    return SOURCE_KEY_SEPARATOR.join((repo_provider or UNKNOWN_PROVIDER, repo, source_name))


def source_identity_filter(
    *,
    tenant_id: int,
    project_id: int,
    source_type: str,
    source_name: str,
    source_key: str,
    repo: str | None = None,
) -> qm.Filter:
    """Match every point of one source, including pre-`source_key` points of the same repo."""
    must: list[qm.Condition] = [
        qm.FieldCondition(key="tenant_id", match=qm.MatchValue(value=str(tenant_id))),
        qm.FieldCondition(key="project_id", match=qm.MatchValue(value=str(project_id))),
        qm.FieldCondition(key="source_type", match=qm.MatchValue(value=source_type)),
    ]
    if source_key == source_name or not repo:
        must.append(qm.FieldCondition(key="source_name", match=qm.MatchValue(value=source_name)))
        return qm.Filter(must=must)
    return qm.Filter(
        must=must,
        should=[
            qm.Filter(must=[qm.FieldCondition(key="source_key", match=qm.MatchValue(value=source_key))]),
            qm.Filter(
                must=[
                    qm.FieldCondition(key="source_name", match=qm.MatchValue(value=source_name)),
                    qm.FieldCondition(key="repo", match=qm.MatchValue(value=repo)),
                    qm.IsEmptyCondition(is_empty=qm.PayloadField(key="source_key")),
                ]
            ),
        ],
    )


def legacy_source_code_filter(*, tenant_id: int | None = None, project_id: int | None = None) -> qm.Filter:
    must: list[qm.Condition] = [
        qm.FieldCondition(key="source_type", match=qm.MatchValue(value=SOURCE_CODE)),
        qm.IsEmptyCondition(is_empty=qm.PayloadField(key="source_key")),
    ]
    if tenant_id is not None:
        must.append(qm.FieldCondition(key="tenant_id", match=qm.MatchValue(value=str(tenant_id))))
    if project_id is not None:
        must.append(qm.FieldCondition(key="project_id", match=qm.MatchValue(value=str(project_id))))
    return qm.Filter(must=must)


def delete_legacy_source_code_points(
    *,
    tenant_id: int | None = None,
    project_id: int | None = None,
    dry_run: bool = False,
    collection_name: str | None = None,
) -> int:
    """Count, then delete unless `dry_run`, source-code points written before `source_key`."""
    target_collection = collection_name or get_settings().qdrant_collection
    client = get_qdrant_client()
    legacy_filter = legacy_source_code_filter(tenant_id=tenant_id, project_id=project_id)
    count = client.count(collection_name=target_collection, count_filter=legacy_filter, exact=True).count
    if count and not dry_run:
        client.delete(
            collection_name=target_collection,
            points_selector=qm.FilterSelector(filter=legacy_filter),
        )
    logger.info(
        "legacy_source_code_points_cleanup",
        tenant_id=tenant_id,
        project_id=project_id,
        collection_name=target_collection,
        matched=count,
        dry_run=dry_run,
    )
    return count
