"""Re-ranking module supporting Cohere Rerank API and local flashrank."""

from __future__ import annotations

from app.agents.ranking import apply_diversity_caps
from app.agents.state import AgentState
from app.config import Settings, get_settings
from app.logging import get_logger

logger = get_logger(__name__)


def _apply_diversity(state: AgentState, settings: Settings) -> AgentState:
    """Apply source diversity caps to the current shortlist (even if reranker off)."""
    chunks = state.get("retrieved_chunks", [])
    # Strict `is True` so MagicMock settings in tests do not auto-enable.
    enabled = getattr(settings, "rag_diversity_caps_enabled", False) is True
    if not enabled or not chunks:
        state["diversity_caps_used"] = False
        return state

    capped = apply_diversity_caps(
        chunks,
        max_per_name=int(getattr(settings, "rag_diversity_max_per_source_name", 2) or 2),
        max_per_type=int(getattr(settings, "rag_diversity_max_per_source_type", 4) or 4),
        enabled=True,
    )
    state["retrieved_chunks"] = capped
    state["insufficient_evidence"] = len(capped) == 0
    state["diversity_caps_used"] = True
    logger.info(
        "diversity_caps_applied",
        input_count=len(chunks),
        output_count=len(capped),
        max_per_name=settings.rag_diversity_max_per_source_name,
        max_per_type=settings.rag_diversity_max_per_source_type,
    )
    return state


def _rerank_cohere(query: str, chunks: list[dict], top_k: int, settings: Settings) -> list[dict]:
    import cohere  # noqa: PLC0415

    client = cohere.Client(api_key=settings.cohere_api_key)
    documents = [
        (chunk.get("payload", {}).get("chunk_text", "") or "")[:2048]
        for chunk in chunks
    ]

    response = client.rerank(
        query=query,
        documents=documents,
        model="rerank-english-v3.0",
        top_n=top_k,
    )

    reranked: list[dict] = []
    for result in response.results:
        chunk = chunks[result.index].copy()
        chunk["rerank_score"] = result.relevance_score
        reranked.append(chunk)
    return reranked


def _rerank_flashrank(query: str, chunks: list[dict], top_k: int, _settings: Settings) -> list[dict]:
    from flashrank import Ranker, RerankRequest  # noqa: PLC0415

    ranker = Ranker()
    passages = [
        {
            "id": chunk.get("id", str(i)),
            "text": (chunk.get("payload", {}).get("chunk_text", "") or "")[:2048],
        }
        for i, chunk in enumerate(chunks)
    ]

    request = RerankRequest(query=query, passages=passages)
    results = ranker.rerank(request)

    id_to_chunk = {chunk.get("id", str(i)): chunk for i, chunk in enumerate(chunks)}
    reranked: list[dict] = []
    for result in results[:top_k]:
        chunk = id_to_chunk[result["id"]].copy()
        chunk["rerank_score"] = result["score"]
        reranked.append(chunk)
    return reranked


_PROVIDERS = ("cohere", "flashrank")


def rerank_chunks(query: str, chunks: list[dict], top_k: int, settings: Settings) -> list[dict]:
    """Re-rank chunks using the configured provider."""
    provider = settings.rag_reranker_provider
    if provider == "cohere":
        fn = _rerank_cohere
    elif provider == "flashrank":
        fn = _rerank_flashrank
    else:
        raise ValueError(f"Unknown reranker provider: {provider!r}. Choose from {list(_PROVIDERS)}")

    if not chunks:
        return []

    logger.info(
        "reranking_started",
        provider=provider,
        input_count=len(chunks),
        top_k=top_k,
    )

    reranked = fn(query, chunks, top_k, settings)

    logger.info(
        "reranking_complete",
        provider=provider,
        output_count=len(reranked),
        top_rerank_score=reranked[0].get("rerank_score") if reranked else None,
    )
    return reranked


def rerank_node(state: AgentState) -> AgentState:
    """LangGraph node: re-rank retrieved chunks if reranker is enabled."""
    settings = get_settings()

    if not settings.rag_reranker_enabled:
        state["rerank_used"] = False
        return _apply_diversity(state, settings)

    chunks = state.get("retrieved_chunks", [])
    if not chunks:
        state["rerank_used"] = False
        return _apply_diversity(state, settings)

    pre_rerank_top = chunks[0]["score"] if chunks else None
    try:
        reranked = rerank_chunks(
            query=state["message"],
            chunks=chunks,
            top_k=settings.rag_rerank_top_k,
            settings=settings,
        )
    except Exception as e:
        # The reranker is an optimization, not a hard dependency. A provider
        # failure (model download blocked, API error, timeout) must not crash the
        # query — degrade to the original dense-retrieval ordering.
        logger.warning(
            "rerank_failed_degrading",
            provider=settings.rag_reranker_provider,
            error=str(e),
            chunk_count=len(chunks),
        )
        state["rerank_used"] = False
        state["rerank_degraded"] = True
        return _apply_diversity(state, settings)

    state["retrieved_chunks"] = reranked
    state["insufficient_evidence"] = len(reranked) == 0
    state["rerank_used"] = True

    post_rerank_top = reranked[0].get("rerank_score") if reranked else None
    logger.info(
        "rerank_node_complete",
        provider=settings.rag_reranker_provider,
        pre_rerank_count=len(chunks),
        post_rerank_count=len(reranked),
        pre_rerank_top_score=pre_rerank_top,
        post_rerank_top_score=post_rerank_top,
    )
    return _apply_diversity(state, settings)
