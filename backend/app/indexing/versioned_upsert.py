"""Versioned vector upsert: activate new revision, then delete stale points."""

from __future__ import annotations

from datetime import UTC, datetime

from qdrant_client.http import models as qm

from app.config import get_settings
from app.context_graph.models import should_project_source
from app.context_graph.projection import enqueue_context_graph_projection
from app.indexing.fingerprint import (
    new_source_revision,
    stable_chunk_point_id,
    update_tenant_index_metadata,
)
from app.indexing.source_identity import build_source_key, source_identity_filter
from app.ingestion.chunking import (
    chunk_text_recursive,
    chunk_text_sentence,
    expand_parent_child_chunks,
)
from app.llm import get_embeddings
from app.logging import get_logger
from app.vectordb.client import get_qdrant_client

logger = get_logger(__name__)


def chunk_text(text: str) -> list[str]:
    settings = get_settings()
    if settings.rag_chunk_strategy == "sentence":
        return chunk_text_sentence(
            text,
            chunk_size=settings.rag_chunk_size,
            chunk_overlap=settings.rag_chunk_overlap,
        )
    return chunk_text_recursive(
        text,
        chunk_size=settings.rag_chunk_size,
        chunk_overlap=settings.rag_chunk_overlap,
    )


def delete_stale_source_revisions(
    *,
    tenant_id: int,
    project_id: int,
    source_name: str,
    source_type: str,
    active_revision: str,
    collection_name: str | None = None,
    source_key: str | None = None,
    repo: str | None = None,
) -> None:
    settings = get_settings()
    target_collection = collection_name or settings.qdrant_collection
    client = get_qdrant_client()
    stale_filter = source_identity_filter(
        tenant_id=tenant_id,
        project_id=project_id,
        source_type=source_type,
        source_name=source_name,
        source_key=source_key or source_name,
        repo=repo,
    )
    stale_filter.must_not = [
        qm.FieldCondition(
            key="source_revision",
            match=qm.MatchValue(value=active_revision),
        )
    ]
    try:
        client.delete(
            collection_name=target_collection,
            points_selector=qm.FilterSelector(filter=stale_filter),
        )
    except Exception as exc:
        logger.error(
            "stale_revision_delete_failed",
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=source_name,
            source_key=source_key,
            source_type=source_type,
            active_revision=active_revision,
            collection_name=target_collection,
            error=str(exc),
        )
        raise


def upsert_chunks_versioned(
    *,
    tenant_id: int,
    project_id: int,
    source_type: str,
    source_name: str,
    source_url: str,
    chunks: list[dict],
    repo: str | None = None,
    repo_provider: str | None = None,
    source_updated_at: datetime | None = None,
    source_revision: str | None = None,
    collection_name: str | None = None,
) -> int:
    """Upsert chunks with stable IDs and revision-based activation."""
    settings = get_settings()
    target_collection = collection_name or settings.qdrant_collection
    revision = source_revision or new_source_revision()
    source_key = build_source_key(
        source_type=source_type,
        source_name=source_name,
        repo=repo,
        repo_provider=repo_provider,
    )
    chunks = expand_parent_child_chunks(
        chunks,
        enabled=settings.rag_parent_child_chunks_enabled,
        summary_max_chars=settings.rag_parent_summary_max_chars,
    )
    embeddings_model = get_embeddings(settings)

    from app.ingestion.contextual import (  # noqa: PLC0415
        build_context_prefix,
        contextualize_for_embedding,
    )

    embed_texts: list[str] = []
    for item in chunks:
        raw = item["text"]
        if settings.rag_contextual_retrieval_enabled:
            meta = item.get("metadata", {})
            prefix = build_context_prefix(
                source_name=source_name,
                source_type=source_type,
                metadata=meta,
                page=item.get("page"),
                section_title=meta.get("section_title"),
            )
            embed_texts.append(contextualize_for_embedding(raw, prefix))
        else:
            embed_texts.append(raw)

    dense_vectors = embeddings_model.embed_documents(embed_texts)

    hybrid = settings.rag_hybrid_search_enabled
    sparse_vectors = None
    if hybrid:
        from app.vectordb.sparse import embed_sparse  # noqa: PLC0415

        sparse_vectors = embed_sparse(embed_texts)

    points: list[qm.PointStruct] = []
    now = int(datetime.now(UTC).timestamp())
    updated = source_updated_at
    if updated is not None and updated.tzinfo is None:
        updated = updated.replace(tzinfo=UTC)
    updated_at = int(updated.timestamp()) if updated is not None else now
    for i, chunk in enumerate(chunks):
        meta = chunk.get("metadata", {})
        payload = {
            "tenant_id": str(tenant_id),
            "project_id": str(project_id),
            "source_type": source_type,
            "source_name": source_name,
            "source_key": source_key,
            "source_url": source_url,
            "source_revision": revision,
            "source_updated_at": updated_at,
            "chunk_text": chunk["text"],
            "video_start_time": chunk.get("video_start_time"),
            "video_end_time": chunk.get("video_end_time"),
            "page": chunk.get("page"),
            "file_path": meta.get("file_path"),
            "start_line": meta.get("start_line"),
            "end_line": meta.get("end_line"),
            "language": meta.get("language"),
            "created_at": now,
            "metadata": meta,
        }
        # Promote actor fields to top-level for Qdrant filterability (briefings).
        for key in ("actor_id", "actor_login", "assignee_id", "assignee_login"):
            value = meta.get(key)
            if value is not None and value != "":
                payload[key] = str(value)
        # Promote task_id to top-level for task-scoped conversation memory (ADR-0007).
        task_value = meta.get("task_id")
        if task_value is not None and task_value != "":
            payload["task_id"] = str(task_value)
        if repo is not None:
            payload["repo"] = repo
        if repo_provider is not None:
            payload["repo_provider"] = repo_provider

        if hybrid:
            vector = {"dense": dense_vectors[i], "sparse": sparse_vectors[i]}
        else:
            vector = dense_vectors[i]

        point_id = stable_chunk_point_id(
            tenant_id=tenant_id,
            project_id=project_id,
            source_type=source_type,
            source_name=source_name,
            source_key=source_key,
            chunk_index=i,
        )
        points.append(qm.PointStruct(id=point_id, vector=vector, payload=payload))

    client = get_qdrant_client()
    client.upsert(collection_name=target_collection, points=points)
    delete_stale_source_revisions(
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=source_name,
        source_type=source_type,
        active_revision=revision,
        collection_name=target_collection,
        source_key=source_key,
        repo=repo,
    )
    if target_collection == settings.qdrant_collection:
        update_tenant_index_metadata(tenant_id, settings)

    if settings.rag_kg_enabled and settings.use_celery and target_collection == settings.qdrant_collection:
        try:
            from app.background.tasks.kg import process_kg_extraction  # noqa: PLC0415

            process_kg_extraction.delay(
                tenant_id=tenant_id,
                project_id=project_id,
                source_name=source_name,
                source_type=source_type,
            )
        except Exception as e:
            logger.warning("kg_enqueue_failed", error=str(e))

    if (
        settings.rag_context_graph_enabled
        and target_collection == settings.qdrant_collection
        and should_project_source(source_type, source_name, chunks)
    ):
        try:
            enqueue_context_graph_projection(
                tenant_id=tenant_id,
                project_id=project_id,
                source_name=source_name,
                source_type=source_type,
            )
        except Exception as e:
            logger.warning(
                "context_graph_enqueue_failed",
                tenant_id=tenant_id,
                project_id=project_id,
                source_name=source_name,
                source_type=source_type,
                error=str(e),
            )

    return len(points)
