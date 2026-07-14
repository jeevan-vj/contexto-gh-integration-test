"""Bounded tool calls before rerank (J4 / A4)."""

from __future__ import annotations

import re

from langgraph.config import get_config

from app.agents.modes import get_agent_mode_from_state, get_mode_capabilities
from app.agents.retrieval import _merge_and_dedupe_chunks
from app.agents.state import AgentState
from app.agents.stream_events import emit_agent_step, get_stream_queue
from app.config import get_settings
from app.logging import get_logger
from app.rag.knowledge_tools import get_document_chunks, search_knowledge


logger = get_logger(__name__)

_SOURCE_NAME_RE = re.compile(r"[\w./-]+\.(?:md|markdown|txt|pdf|py|ts|tsx|js)\b", re.IGNORECASE)


def _tools_enabled(state: AgentState, settings) -> bool:
    return get_mode_capabilities(state, settings)["tools_enabled"]


def _extract_source_hints(message: str) -> list[str]:
    return list(dict.fromkeys(_SOURCE_NAME_RE.findall(message)))[:3]


def agent_tools_node(state: AgentState) -> AgentState:
    settings = get_settings()
    try:
        stream_queue = get_stream_queue(get_config())
    except Exception:
        stream_queue = None

    if not _tools_enabled(state, settings):
        state["tool_call_count"] = 0
        return state

    tenant_id = state["tenant_id"]
    project_id = state.get("project_id")
    message = state["message"]
    max_calls = settings.rag_max_tool_calls
    tool_lists: list[list[dict]] = []
    calls = 0

    search_hits = search_knowledge(
        message,
        tenant_id=tenant_id,
        project_id=project_id,
        limit=settings.rag_top_k,
    )
    if search_hits:
        tool_lists.append(search_hits)
        calls += 1

    for source_name in _extract_source_hints(message):
        if calls >= max_calls:
            break
        doc_chunks = get_document_chunks(
            tenant_id=tenant_id,
            source_name=source_name,
            project_id=project_id,
        )
        if doc_chunks:
            tool_lists.append(doc_chunks)
            calls += 1

    state["tool_call_count"] = calls
    existing = state.get("retrieved_chunks") or []
    if tool_lists:
        merged = _merge_and_dedupe_chunks([existing, *tool_lists])
        state["retrieved_chunks"] = merged

    logger.info(
        "agent_tools_complete",
        tool_call_count=calls,
        chunk_count=len(state.get("retrieved_chunks") or []),
    )
    emit_agent_step(
        stream_queue,
        "agent_tools",
        f"Called {calls} knowledge tool{'s' if calls != 1 else ''}",
        {"tool_call_count": calls, "chunk_count": len(state.get("retrieved_chunks") or [])},
        mode=get_agent_mode_from_state(state),
        step_kind="tooling",
    )
    return state


def route_after_retrieve_with_tools(state: AgentState) -> str:
    if state.get("error_node"):
        return "end_on_error"
    return "agent_tools"
