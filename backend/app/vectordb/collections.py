from qdrant_client.http import models as qm

from app.config import get_settings
from app.llm import get_embeddings
from app.logging import get_logger
from app.vectordb.client import get_qdrant_client


logger = get_logger(__name__)

KNOWN_EMBEDDING_DIMENSIONS: dict[str, int] = {
    # OpenAI / Azure OpenAI
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
    # Ollama
    "nomic-embed-text": 768,
    "mxbai-embed-large": 1024,
    "all-minilm": 384,
    # AWS Bedrock
    "amazon.titan-embed-text-v2:0": 1024,
    "amazon.titan-embed-text-v1": 1536,
    "cohere.embed-english-v3": 1024,
    "cohere.embed-multilingual-v3": 1024,
    # Google Gemini
    "models/text-embedding-004": 768,
    "models/embedding-001": 768,
}

_EMBEDDING_MODEL_FIELD: dict[str, str] = {
    "openai": "openai_embedding_model",
    "ollama": "ollama_embedding_model",
    "azure_openai": "azure_openai_embedding_model",
    "bedrock": "aws_bedrock_embedding_model",
    "gemini": "gemini_embedding_model",
    "generic_openai": "generic_openai_embedding_model",
}


class EmbeddingDimensionMismatchError(Exception):
    """Raised when collection vector size doesn't match embedding model dimension."""


def _get_embedding_model_name() -> str:
    """Resolve the embedding model name from config regardless of provider."""
    settings = get_settings()
    field = _EMBEDDING_MODEL_FIELD.get(settings.embedding_provider.lower())
    if field:
        return getattr(settings, field, "unknown")
    return "unknown"


def get_embedding_dimension() -> int:
    """Get the vector dimension for the active embedding model."""
    settings = get_settings()
    model = _get_embedding_model_name()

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


def _extract_dense_vector_size(collection_info, hybrid: bool) -> int | None:
    """Read the dense vector dimension from an existing collection."""
    vectors = collection_info.config.params.vectors
    if hybrid:
        if isinstance(vectors, dict):
            dense_vec = vectors.get("dense")
            if dense_vec:
                return dense_vec.size
        return None
    if isinstance(vectors, qm.VectorParams):
        return vectors.size
    if isinstance(vectors, dict):
        default_vec = vectors.get("")
        if default_vec:
            return default_vec.size
    return None


def ensure_collection(
    vector_size: int | None = None,
    *,
    collection_name: str | None = None,
) -> int:
    """Ensure Qdrant collection exists with correct vector dimension.

    Returns the vector dimension used.
    Raises EmbeddingDimensionMismatchError if existing collection has wrong dimension.
    """
    settings = get_settings()
    target_collection = collection_name or settings.qdrant_collection
    client = get_qdrant_client()

    if vector_size is None:
        vector_size = get_embedding_dimension()

    logger.info(
        "ensure_collection_start",
        collection=target_collection,
        expected_vector_size=vector_size,
        embedding_provider=settings.embedding_provider,
    )

    collections = [c.name for c in client.get_collections().collections]

    hybrid = settings.rag_hybrid_search_enabled

    if target_collection in collections:
        collection_info = client.get_collection(target_collection)
        existing_size = _extract_dense_vector_size(collection_info, hybrid)

        if existing_size and existing_size != vector_size:
            raise EmbeddingDimensionMismatchError(
                f"Collection '{target_collection}' has vector size {existing_size}, "
                f"but embedding model requires {vector_size}. "
                f"Delete the collection or switch to a compatible embedding model."
            )

        if hybrid:
            has_sparse = bool(collection_info.config.params.sparse_vectors)
            has_named_dense = (
                isinstance(collection_info.config.params.vectors, dict)
                and "dense" in collection_info.config.params.vectors
            )
            if not has_named_dense or not has_sparse:
                raise EmbeddingDimensionMismatchError(
                    f"Hybrid search is enabled but collection '{target_collection}' "
                    f"lacks named 'dense'/'sparse' vectors. "
                    f"Run 'python scripts/migrate_hybrid.py' to migrate, then restart."
                )

        logger.info(
            "collection_exists_validated",
            collection=target_collection,
            vector_size=existing_size,
            hybrid=hybrid,
        )
    else:
        if hybrid:
            client.create_collection(
                collection_name=target_collection,
                vectors_config={
                    "dense": qm.VectorParams(size=vector_size, distance=qm.Distance.COSINE),
                },
                sparse_vectors_config={
                    "sparse": qm.SparseVectorParams(modifier=qm.Modifier.IDF),
                },
            )
        else:
            client.create_collection(
                collection_name=target_collection,
                vectors_config=qm.VectorParams(size=vector_size, distance=qm.Distance.COSINE),
            )
        logger.info(
            "collection_created",
            collection=target_collection,
            vector_size=vector_size,
            hybrid=hybrid,
        )

    for field_name in [
        "tenant_id",
        "project_id",
        "source_type",
        "source_name",
        "source_key",
        "file_path",
        "created_at",
        "repo",
    ]:
        try:
            schema_type = qm.PayloadSchemaType.KEYWORD
            if field_name == "created_at":
                schema_type = qm.PayloadSchemaType.INTEGER
            client.create_payload_index(
                collection_name=target_collection,
                field_name=field_name,
                field_schema=schema_type,
            )
        except Exception:
            pass

    return vector_size
