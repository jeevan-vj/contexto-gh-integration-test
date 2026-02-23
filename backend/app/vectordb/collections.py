from qdrant_client.http import models as qm

from app.config import get_settings
from app.vectordb.client import get_qdrant_client


def ensure_collection(vector_size: int = 1536) -> None:
    settings = get_settings()
    client = get_qdrant_client()

    collections = [c.name for c in client.get_collections().collections]
    if settings.qdrant_collection not in collections:
        client.create_collection(
            collection_name=settings.qdrant_collection,
            vectors_config=qm.VectorParams(size=vector_size, distance=qm.Distance.COSINE),
        )

    for field_name in ["tenant_id", "project_id", "source_type", "source_name", "created_at"]:
        try:
            schema_type = qm.PayloadSchemaType.KEYWORD
            if field_name == "created_at":
                schema_type = qm.PayloadSchemaType.INTEGER
            client.create_payload_index(
                collection_name=settings.qdrant_collection,
                field_name=field_name,
                field_schema=schema_type,
            )
        except Exception:
            pass
