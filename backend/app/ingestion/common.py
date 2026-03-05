import uuid
from datetime import UTC, datetime

from langchain_text_splitters import RecursiveCharacterTextSplitter
from qdrant_client.http import models as qm

from app.config import get_settings
from app.llm import get_embeddings
from app.vectordb.client import get_qdrant_client


def chunk_text(text: str) -> list[str]:
    splitter = RecursiveCharacterTextSplitter(chunk_size=900, chunk_overlap=150)
    return [chunk for chunk in splitter.split_text(text) if chunk.strip()]


def upsert_chunks(*, tenant_id: int, project_id: int, source_type: str, source_name: str, source_url: str, chunks: list[dict]) -> int:
    settings = get_settings()
    embeddings_model = get_embeddings(settings)

    texts = [item["text"] for item in chunks]
    vectors = embeddings_model.embed_documents(texts)

    points: list[qm.PointStruct] = []
    now = int(datetime.now(UTC).timestamp())
    for chunk, vector in zip(chunks, vectors, strict=True):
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
        points.append(qm.PointStruct(id=str(uuid.uuid4()), vector=vector, payload=payload))

    client = get_qdrant_client()
    client.upsert(collection_name=settings.qdrant_collection, points=points)
    return len(points)
