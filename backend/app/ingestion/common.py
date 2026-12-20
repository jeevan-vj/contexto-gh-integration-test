import uuid
from datetime import UTC, datetime

from qdrant_client.http import models as qm

from app.config import get_settings
from app.indexing.fingerprint import update_tenant_index_metadata
from app.indexing.source_identity import build_source_key, source_identity_filter
from app.indexing.versioned_upsert import upsert_chunks_versioned
from app.ingestion.chunking import (
    chunk_text_recursive,
    chunk_text_sentence,
    expand_parent_child_chunks,
)
from app.llm import get_embeddings
from app.vectordb.client import get_qdrant_client
from app.vectordb.delete import delete_chunks_by_source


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


def upsert_chunks(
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
) -> int:
    """Upsert chunks using versioned replacement (stable IDs + revision cleanup)."""
    settings = get_settings()
    if settings.indexing_use_legacy_delete_before:
        return upsert_chunks_legacy_delete_before(
            tenant_id=tenant_id,
            project_id=project_id,
            source_type=source_type,
            source_name=source_name,
            source_url=source_url,
            chunks=chunks,
            repo=repo,
            repo_provider=repo_provider,
        )
    return upsert_chunks_versioned(
        tenant_id=tenant_id,
        project_id=project_id,
        source_type=source_type,
        source_name=source_name,
        source_url=source_url,
        chunks=chunks,
        repo=repo,
        repo_provider=repo_provider,
        source_updated_at=source_updated_at,
    )


def upsert_chunks_legacy_delete_before(
    *,
    tenant_id: int,
    project_id: int,
    source_type: str,
    source_name: str,
    source_url: str,
    chunks: list[dict],
    repo: str | None = None,
    repo_provider: str | None = None,
) -> int:
    """Legacy delete-before-upsert path retained for rollback only."""
    settings = get_settings()
    source_key = build_source_key(
        source_type=source_type,
        source_name=source_name,
        repo=repo,
        repo_provider=repo_provider,
    )
    if source_key == source_name:
        delete_chunks_by_source(
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=source_name,
            source_type=source_type,
        )
    else:
        get_qdrant_client().delete(
            collection_name=settings.qdrant_collection,
            points_selector=qm.FilterSelector(
                filter=source_identity_filter(
                    tenant_id=tenant_id,
                    project_id=project_id,
                    source_type=source_type,
                    source_name=source_name,
                    source_key=source_key,
                    repo=repo,
                )
            ),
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
    for i, chunk in enumerate(chunks):
        meta = chunk.get("metadata", {})
        payload = {
            "tenant_id": str(tenant_id),
            "project_id": str(project_id),
            "source_type": source_type,
            "source_name": source_name,
            "source_key": source_key,
            "source_url": source_url,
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

        points.append(qm.PointStruct(id=str(uuid.uuid4()), vector=vector, payload=payload))

    client = get_qdrant_client()
    client.upsert(collection_name=settings.qdrant_collection, points=points)
    _update_tenant_index_metadata(tenant_id, settings)
    return len(points)


def _update_tenant_index_metadata(tenant_id: int, settings) -> None:
    update_tenant_index_metadata(tenant_id, settings)
