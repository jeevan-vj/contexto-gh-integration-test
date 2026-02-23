from langchain_openai import OpenAIEmbeddings

from app.agents.state import AgentState
from app.config import get_settings
from app.logging import get_logger
from app.vectordb.search import search_chunks


logger = get_logger(__name__)


def retrieval_node(state: AgentState) -> AgentState:
    settings = get_settings()
    logger.info("retrieval_started", tenant_id=state["tenant_id"], project_id=state.get("project_id"))
    embeddings = OpenAIEmbeddings(model=settings.openai_embedding_model, api_key=settings.openai_api_key)
    query_vector = embeddings.embed_query(state["message"])

    chunks = search_chunks(query_vector=query_vector, tenant_id=state["tenant_id"], project_id=state.get("project_id"), limit=8)
    state["retrieved_chunks"] = chunks
    top_score = chunks[0]["score"] if chunks else None
    logger.info("retrieval_complete", chunk_count=len(chunks), top_score=top_score)
    return state
