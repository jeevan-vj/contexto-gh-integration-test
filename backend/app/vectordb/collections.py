from qdrant_client.http import models as qm

from app.config import get_settings
from app.llm import get_embeddings
from app.logging import get_logger
from app.vectordb.client import get_qdrant_client


logger = get_logger(__name__)

KNOWN_EMBEDDING_DIMENSIONS: dict[str, int] = {
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
    "nomic-embed-text": 768,
    "mxbai-embed-large": 1024,
    "all-minilm": 384,
}


class EmbeddingDimensionMismatchError(Exception):
    """Raised when collection vector size doesn't match embedding model dimension."""


def get_embedding_dimension() -> int:
    """Get the vector dimension for the active embedding model."""
    settings = get_settings()

    if settings.embedding_provider.lower() == "openai":
        model = settings.openai_embedding_model
    else:
        model = settings.ollama_embedding_model

    if model in KNOWN_EMBEDDING_DIMENSIONS:
        return KNOWN_EMBEDDING_DIMENSIONS[model]

    logger.warning(
        "unknown_embedding_model_probing_dimension",
        model=model,
        provider=settings.embedding_provider,
    )
    embeddings = get_embeddings(settings)
    sample_vector = embeddings.embed_query("dimension probe")
    return len(sample_vector)


def ensure_collection(vector_size: int | None = None) -> int:
    """Ensure Qdrant collection exists with correct vector dimension.
    
    Returns the vector dimension used.
    Raises EmbeddingDimensionMismatchError if existing collection has wrong dimension.
    """
    settings = get_settings()
    client = get_qdrant_client()

    if vector_size is None:
        vector_size = get_embedding_dimension()

    logger.info(
        "ensure_collection_start",
        collection=settings.qdrant_collection,
        expected_vector_size=vector_size,
        embedding_provider=settings.embedding_provider,
    )

    collections = [c.name for c in client.get_collections().collections]

    if settings.qdrant_collection in collections:
        collection_info = client.get_collection(settings.qdrant_collection)
        existing_size = None

        if isinstance(collection_info.config.params.vectors, qm.VectorParams):
            existing_size = collection_info.config.params.vectors.size
        elif isinstance(collection_info.config.params.vectors, dict):
            default_vec = collection_info.config.params.vectors.get("")
            if default_vec:
                existing_size = default_vec.size

        if existing_size and existing_size != vector_size:
            raise EmbeddingDimensionMismatchError(
                f"Collection '{settings.qdrant_collection}' has vector size {existing_size}, "
                f"but embedding model requires {vector_size}. "
                f"Delete the collection or switch to a compatible embedding model."
            )

        logger.info(
            "collection_exists_validated",
            collection=settings.qdrant_collection,
            vector_size=existing_size,
        )
    else:
        client.create_collection(
            collection_name=settings.qdrant_collection,
            vectors_config=qm.VectorParams(size=vector_size, distance=qm.Distance.COSINE),
        )
        logger.info(
            "collection_created",
            collection=settings.qdrant_collection,
            vector_size=vector_size,
        )

    for field_name in ["tenant_id", "project_id", "source_type", "source_name", "file_path", "created_at"]:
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

    return vector_size
