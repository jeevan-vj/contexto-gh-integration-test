"""Query decomposition before retrieval (A3)."""

from __future__ import annotations

from langgraph.config import get_config

from app.agents.modes import get_agent_mode_from_state, get_mode_capabilities
from app.agents.state import AgentState
from app.agents.stream_events import emit_agent_step, get_stream_queue
from app.config import get_settings
from app.llm.factory import get_chat_llm_for_request
from app.logging import get_logger


logger = get_logger(__name__)


def _planner_enabled(state: AgentState, settings) -> bool:
    return get_mode_capabilities(state, settings)["planner_enabled"]


def decompose_queries(
    message: str,
    *,
    enabled: bool,
    max_queries: int = 3,
    model_id: str | None = None,
) -> list[str]:
    if not enabled or not message.strip():
        return [message]

    settings = get_settings()
    llm = get_chat_llm_for_request(model_id, settings, temperature=0)
    prompt = f"""Break this support question into up to {max_queries} focused search queries for a knowledge base.
Return one query per line, no numbering or bullets.

QUESTION: {message.strip()}
"""
    try:
        response = llm.invoke(prompt)
        text = response.content if hasattr(response, "content") else str(response)
        lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
        queries = lines[:max_queries] if lines else [message]
        logger.info("planner_decomposed", query_count=len(queries))
        return queries
    except Exception as exc:
        logger.warning("planner_failed", error=str(exc))
        return [message]


def planner_node(state: AgentState) -> AgentState:
    settings = get_settings()
    try:
        stream_queue = get_stream_queue(get_config())
    except Exception:
        stream_queue = None
    if not _planner_enabled(state, settings):
        state["sub_queries"] = None
        return state

    sub_queries = decompose_queries(
        state["message"],
        enabled=True,
        max_queries=settings.rag_planner_max_queries,
        model_id=state.get("model_id"),
    )
    state["sub_queries"] = sub_queries
    emit_agent_step(
        stream_queue,
        "planner",
        f"Decomposed into {len(sub_queries)} search quer{'y' if len(sub_queries) == 1 else 'ies'}",
        {"queries": sub_queries},
        mode=get_agent_mode_from_state(state),
        step_kind="planning",
    )
    return state


def route_after_planner(state: AgentState) -> str:
    if state.get("error_node"):
        return "end_on_error"
    return "retrieve"
