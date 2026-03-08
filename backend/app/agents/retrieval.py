from app.agents.state import AgentState
from app.config import get_settings
from app.llm import get_chat_llm, get_embeddings
from app.logging import get_logger
from app.vectordb.search import search_chunks


logger = get_logger(__name__)


def _expand_query_with_context(message: str, chat_history: list[dict], settings) -> str:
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

    llm = get_chat_llm(settings, temperature=0)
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


def _needs_expansion(chunks: list[dict], settings) -> bool:
    """Quality gate: decide whether initial retrieval is strong enough or needs expansion."""
    if len(chunks) < settings.rag_expansion_min_chunks:
        return True
    if chunks and chunks[0]["score"] < settings.rag_expansion_score_threshold:
        return True
    return False


def retrieval_node(state: AgentState) -> AgentState:
    settings = get_settings()
    chat_history = state.get("chat_history", [])
    logger.info(
        "retrieval_started",
        tenant_id=state["tenant_id"],
        project_id=state.get("project_id"),
        history_length=len(chat_history),
    )

    original_query = state["message"]
    embeddings = get_embeddings(settings)
    original_vector = embeddings.embed_query(original_query)

    original_chunks = search_chunks(
        query_vector=original_vector,
        tenant_id=state["tenant_id"],
        project_id=state.get("project_id"),
    )

    all_chunk_lists = [original_chunks]
    expansion_used = False

    if _needs_expansion(original_chunks, settings):
        expanded_query = _expand_query_with_context(original_query, chat_history, settings)
        if expanded_query != original_query:
            expanded_vector = embeddings.embed_query(expanded_query)
            expanded_chunks = search_chunks(
                query_vector=expanded_vector,
                tenant_id=state["tenant_id"],
                project_id=state.get("project_id"),
            )
            all_chunk_lists.append(expanded_chunks)
            expansion_used = True

    merged_chunks = _merge_and_dedupe_chunks(all_chunk_lists)
    final_chunks = merged_chunks[: settings.rag_top_k]

    state["retrieved_chunks"] = final_chunks
    state["insufficient_evidence"] = len(final_chunks) == 0

    top_score = final_chunks[0]["score"] if final_chunks else None
    logger.info(
        "retrieval_complete",
        chunk_count=len(final_chunks),
        top_score=top_score,
        insufficient_evidence=state["insufficient_evidence"],
        search_query=original_query[:50],
        expansion_used=expansion_used,
    )
    return state
