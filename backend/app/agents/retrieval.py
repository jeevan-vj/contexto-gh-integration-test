from app.agents.modes import get_mode_capabilities
from app.agents.ranking import apply_recency_decay, parse_half_lives_json
from app.agents.state import AgentState
from app.config import get_settings
from app.llm import get_embeddings
from app.llm.factory import get_chat_llm_for_request
from app.logging import get_logger
from app.vectordb.search import search_chunks


logger = get_logger(__name__)
POLICY_SOURCE_KEYWORDS = ("policy", "compliance", "handbook", "sop", "standard")


def _expand_query_with_context(message: str, chat_history: list[dict], settings, model_id: str | None = None) -> str:
    """Expand a vague follow-up query using conversation context."""
    if not chat_history:
        return message

    vague_indicators = [
        len(message.split()) < 5,
        any(word in message.lower() for word in ["it", "they", "that", "this", "the data", "more", "list"]),
    ]

    if not any(vague_indicators):
        return message

    recent_history = chat_history[-4:]
    history_text = "\n".join([
        f"{'User' if m.get('role') == 'user' else 'Assistant'}: {m.get('content', '')[:300]}"
        for m in recent_history
    ])

    llm = get_chat_llm_for_request(model_id, settings, temperature=0)
    expansion_prompt = f"""Given this conversation history and a follow-up question, rewrite the question to be self-contained and specific for a knowledge base search.

CONVERSATION HISTORY:
{history_text}

FOLLOW-UP QUESTION: {message}

Rewrite the question to include the specific topic/subject from the conversation. Keep it concise (under 50 words).
Return ONLY the rewritten question, nothing else."""

    try:
        response = llm.invoke(expansion_prompt)
        expanded = response.content.strip() if hasattr(response, 'content') else str(response).strip()
        logger.info("query_expanded", original=message, expanded=expanded[:100])
        return expanded
    except Exception as e:
        logger.warning("query_expansion_failed", error=str(e))
        return message


def _merge_and_dedupe_chunks(chunks_list: list[list[dict]]) -> list[dict]:
    """Merge multiple chunk lists and dedupe by chunk id, keeping highest score."""
    seen: dict[str, dict] = {}
    for chunks in chunks_list:
        for chunk in chunks:
            chunk_id = chunk["id"]
            if chunk_id not in seen or chunk["score"] > seen[chunk_id]["score"]:
                seen[chunk_id] = chunk
    return sorted(seen.values(), key=lambda c: c["score"], reverse=True)


def _rrf_merge(chunks_list: list[list[dict]], k: int = 60) -> list[dict]:
    """Reciprocal Rank Fusion: merge rankings with RRF score = sum(1/(k+rank))."""
    scores: dict[str, float] = {}
    for chunks in chunks_list:
        for rank, chunk in enumerate(chunks, start=1):
            cid = chunk["id"]
            scores[cid] = scores.get(cid, 0) + 1 / (k + rank)

    seen: dict[str, dict] = {}
    for chunks in chunks_list:
        for chunk in chunks:
            cid = chunk["id"]
            if cid not in seen:
                seen[cid] = {**chunk, "score": scores.get(cid, 0)}
    return sorted(seen.values(), key=lambda c: c["score"], reverse=True)


def _needs_expansion(chunks: list[dict], settings) -> bool:
    """Quality gate: decide whether initial retrieval is strong enough or needs expansion."""
    if len(chunks) < settings.rag_expansion_min_chunks:
        return True
    if chunks and chunks[0]["score"] < settings.rag_expansion_score_threshold:
        return True
    return False


def _filter_policy_chunks(chunks: list[dict]) -> list[dict]:
    filtered: list[dict] = []
    for chunk in chunks:
        payload = chunk.get("payload", {})
        source_name = str(payload.get("source_name", "")).lower()
        source_type = str(payload.get("source_type", "")).lower()
        if any(keyword in source_name for keyword in POLICY_SOURCE_KEYWORDS):
            filtered.append(chunk)
            continue
        if source_type in {"confluence_page", "jira_issue"} and any(
            keyword in str(payload.get("chunk_text", "")).lower() for keyword in ("policy", "must", "shall", "required")
        ):
            filtered.append(chunk)
    return filtered


def _make_sparse_query_vector(query: str, settings):
    """Generate sparse query vector when hybrid search is enabled, or return None."""
    if not settings.rag_hybrid_search_enabled:
        return None
    from app.vectordb.sparse import embed_sparse_query
    return embed_sparse_query(query)


def _boost_resolved_incident_chunks(chunks: list[dict], query: str) -> list[dict]:
    """Prioritize prior incident memories when query likely references repeated incidents."""
    query_lower = query.lower()
    boosted: list[dict] = []
    for chunk in chunks:
        payload = chunk.get("payload", {})
        source_type = str(payload.get("source_type") or "")
        score = float(chunk.get("score") or 0.0)
        if source_type == "resolved_incident":
            score += 0.25
            metadata = payload.get("metadata", {})
            issue_key = str(metadata.get("issue_key") or "").strip()
            if issue_key and issue_key.lower() in query_lower:
                score += 0.25
            chunk_text = str(payload.get("chunk_text") or "").lower()
            if chunk_text and any(token in chunk_text for token in query_lower.split()[:8]):
                score += 0.1
        boosted.append({**chunk, "score": score})
    return sorted(boosted, key=lambda c: c["score"], reverse=True)


def retrieval_node(state: AgentState) -> AgentState:
    settings = get_settings()
    capabilities = get_mode_capabilities(state, settings)
    chat_history = state.get("chat_history", [])
    hybrid = settings.rag_hybrid_search_enabled
    retrieve_pass = state.get("retrieve_pass", 0) + 1
    state["retrieve_pass"] = retrieve_pass
    force_expansion = bool(state.get("force_query_expansion"))

    logger.info(
        "retrieval_started",
        tenant_id=state["tenant_id"],
        project_id=state.get("project_id"),
        history_length=len(chat_history),
        hybrid=hybrid,
        retrieve_pass=retrieve_pass,
        force_expansion=force_expansion,
    )

    original_query = state["message"]
    rewritten_query = state.get("rewritten_query")
    retrieval_query = rewritten_query.strip() if isinstance(rewritten_query, str) and rewritten_query.strip() else original_query
    sub_queries = state.get("sub_queries")
    search_queries = sub_queries if sub_queries else [retrieval_query]
    embeddings = get_embeddings(settings)

    retrieval_limit = settings.rag_top_k
    if settings.rag_reranker_enabled:
        retrieval_limit = settings.rag_rerank_top_k * settings.rag_rerank_candidate_multiplier

    all_chunk_lists: list[list[dict]] = []
    for query in search_queries:
        query_vector = embeddings.embed_query(query)
        sparse_vector = _make_sparse_query_vector(query, settings)
        all_chunk_lists.append(
            search_chunks(
                query_vector=query_vector,
                tenant_id=state["tenant_id"],
                project_id=state.get("project_id"),
                sparse_vector=sparse_vector,
                limit=retrieval_limit,
            )
        )

    original_vector = embeddings.embed_query(retrieval_query)
    original_sparse = _make_sparse_query_vector(retrieval_query, settings)
    if sub_queries and retrieval_query not in sub_queries:
        original_chunks = search_chunks(
            query_vector=original_vector,
            tenant_id=state["tenant_id"],
            project_id=state.get("project_id"),
            sparse_vector=original_sparse,
            limit=retrieval_limit,
        )
        all_chunk_lists.append(original_chunks)

    primary_chunks = _merge_and_dedupe_chunks(all_chunk_lists) if all_chunk_lists else []
    expansion_used = False

    if force_expansion or _needs_expansion(primary_chunks, settings):
        expanded_query = _expand_query_with_context(retrieval_query, chat_history, settings, state.get("model_id"))
        if expanded_query != retrieval_query:
            expanded_vector = embeddings.embed_query(expanded_query)
            expanded_sparse = _make_sparse_query_vector(expanded_query, settings)
            expanded_chunks = search_chunks(
                query_vector=expanded_vector,
                tenant_id=state["tenant_id"],
                project_id=state.get("project_id"),
                sparse_vector=expanded_sparse,
                limit=retrieval_limit,
            )
            all_chunk_lists.append(expanded_chunks)
            expansion_used = True

    if settings.rag_kg_enabled:
        try:
            from app.kg.search import search_chunks_via_graph

            kg_chunks = search_chunks_via_graph(
                query=retrieval_query,
                tenant_id=state["tenant_id"],
                project_id=state.get("project_id"),
                limit=retrieval_limit,
                settings=settings,
            )
            if kg_chunks:
                all_chunk_lists.append(kg_chunks)
        except Exception as e:
            logger.warning("kg_search_failed", error=str(e))

    if len(all_chunk_lists) > 1:
        merged_chunks = _rrf_merge(all_chunk_lists)[:retrieval_limit]
    else:
        merged_chunks = _merge_and_dedupe_chunks(all_chunk_lists)[:retrieval_limit]
    final_chunks = merged_chunks
    if capabilities["strict_policy"]:
        final_chunks = _filter_policy_chunks(final_chunks)
    final_chunks = _boost_resolved_incident_chunks(final_chunks, retrieval_query)

    # Strict `is True` so MagicMock settings in tests do not auto-enable.
    recency_enabled = getattr(settings, "rag_recency_decay_enabled", False) is True
    if recency_enabled:
        final_chunks = apply_recency_decay(
            final_chunks,
            half_lives=parse_half_lives_json(getattr(settings, "rag_recency_half_lives_json", "") or ""),
            enabled=True,
        )
    state["recency_decay_used"] = recency_enabled and len(final_chunks) > 0

    state["retrieved_chunks"] = final_chunks
    state["insufficient_evidence"] = len(final_chunks) == 0
    state["hybrid_search_used"] = hybrid

    top_score = final_chunks[0]["score"] if final_chunks else None
    logger.info(
        "retrieval_complete",
        chunk_count=len(final_chunks),
        top_score=top_score,
        insufficient_evidence=state["insufficient_evidence"],
        search_query=retrieval_query[:50],
        rewritten_query_used=retrieval_query != original_query,
        expansion_used=expansion_used,
        hybrid=hybrid,
        recency_decay_used=state["recency_decay_used"],
    )
    return state
