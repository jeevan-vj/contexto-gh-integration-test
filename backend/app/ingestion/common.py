import uuid
from datetime import UTC, datetime

from langchain_text_splitters import RecursiveCharacterTextSplitter
from qdrant_client.http import models as qm

from app.config import get_settings
from app.llm import get_embeddings
from app.vectordb.client import get_qdrant_client
from app.vectordb.delete import delete_chunks_by_source


def chunk_text(text: str) -> list[str]:
    splitter = RecursiveCharacterTextSplitter(chunk_size=900, chunk_overlap=150)
    return [chunk for chunk in splitter.split_text(text) if chunk.strip()]


def upsert_chunks(
    *,
    tenant_id: int,
    project_id: int,
    source_type: str,
    source_name: str,
    source_url: str,
    chunks: list[dict],
    repo: str | None = None,
) -> int:
    """Upsert chunks, replacing any existing chunks for this source (delete-before-upsert)."""
    delete_chunks_by_source(
        tenant_id=tenant_id,
        project_id=project_id,
        source_name=source_name,
        source_type=source_type,
    )
    settings = get_settings()
    embeddings_model = get_embeddings(settings)

    texts = [item["text"] for item in chunks]
    dense_vectors = embeddings_model.embed_documents(texts)

    hybrid = settings.rag_hybrid_search_enabled
    sparse_vectors = None
    if hybrid:
        from app.vectordb.sparse import embed_sparse
        sparse_vectors = embed_sparse(texts)

    points: list[qm.PointStruct] = []
    now = int(datetime.now(UTC).timestamp())
    for i, chunk in enumerate(chunks):
        meta = chunk.get("metadata", {})
        payload = {
            "tenant_id": str(tenant_id),
            "project_id": str(project_id),
            "source_type": source_type,
            "source_name": source_name,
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
        if repo is not None:
            payload["repo"] = repo

        if hybrid:
            vector = {
                "dense": dense_vectors[i],
                "sparse": sparse_vectors[i],
            }
        else:
            vector = dense_vectors[i]

        points.append(qm.PointStruct(id=str(uuid.uuid4()), vector=vector, payload=payload))

    client = get_qdrant_client()
    client.upsert(collection_name=settings.qdrant_collection, points=points)
    return len(points)
