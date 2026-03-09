from functools import lru_cache

from qdrant_client.http import models as qm

from app.config import get_settings
from app.logging import get_logger


logger = get_logger(__name__)

_FASTEMBED_AVAILABLE = True
try:
    from fastembed import SparseTextEmbedding
except ImportError:
    _FASTEMBED_AVAILABLE = False
    SparseTextEmbedding = None  # type: ignore[assignment,misc]


@lru_cache(maxsize=1)
def _get_sparse_model():
    if not _FASTEMBED_AVAILABLE:
        raise ImportError(
            "fastembed is required for hybrid search. "
            "Install it with: pip install fastembed"
        )
    settings = get_settings()
    logger.info("loading_sparse_model", model=settings.rag_sparse_model)
    return SparseTextEmbedding(model_name=settings.rag_sparse_model)


def embed_sparse(texts: list[str]) -> list[qm.SparseVector]:
    """Generate BM25 sparse vectors for a list of texts."""
    model = _get_sparse_model()
    raw_embeddings = list(model.embed(texts))
    return [
        qm.SparseVector(
            indices=emb.indices.tolist(),
            values=emb.values.tolist(),
        )
        for emb in raw_embeddings
    ]


def embed_sparse_query(text: str) -> qm.SparseVector:
    """Generate a BM25 sparse vector for a single query string."""
    model = _get_sparse_model()
    raw_embeddings = list(model.query_embed(text))
    emb = raw_embeddings[0]
    return qm.SparseVector(
        indices=emb.indices.tolist(),
        values=emb.values.tolist(),
    )
