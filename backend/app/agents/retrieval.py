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
    
    recent_history = chat_history[-4:]  # Last 2 exchanges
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


def retrieval_node(state: AgentState) -> AgentState:
    settings = get_settings()
    chat_history = state.get("chat_history", [])
    logger.info("retrieval_started", tenant_id=state["tenant_id"], project_id=state.get("project_id"), history_length=len(chat_history))
    
    search_query = _expand_query_with_context(state["message"], chat_history, settings)
    
    embeddings = get_embeddings(settings)
    query_vector = embeddings.embed_query(search_query)

    chunks = search_chunks(query_vector=query_vector, tenant_id=state["tenant_id"], project_id=state.get("project_id"), limit=8)
    state["retrieved_chunks"] = chunks
    top_score = chunks[0]["score"] if chunks else None
    logger.info("retrieval_complete", chunk_count=len(chunks), top_score=top_score, search_query=search_query[:50])
    return state
