"""Bounded Tavily fallback for weak tenant knowledge-base evidence."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx
from langgraph.config import get_config

from app.agents.modes import get_agent_mode_from_state
from app.agents.state import AgentState
from app.agents.stream_events import emit_agent_step, get_stream_queue
from app.config import get_settings
from app.logging import get_logger
from app.security.guardrails import redact_pii


logger = get_logger(__name__)
TAVILY_SEARCH_URL = "https://api.tavily.com/search"
MAX_QUERY_CHARS = 500
MAX_RESULT_CONTENT_CHARS = 2_000


def _https_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    parsed = urlparse(candidate)
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    return candidate


def _stable_web_id(url: str) -> str:
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    return f"web:{digest}"


def normalize_tavily_results(
    results: Any,
    *,
    fetched_at: str,
    max_results: int,
) -> list[dict[str, Any]]:
    """Normalize provider data into Contexto's retrieved chunk shape."""
    if not isinstance(results, list):
        return []

    normalized: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for item in results:
        if not isinstance(item, dict):
            continue
        url = _https_url(item.get("url"))
        content = item.get("content")
        if url is None or url in seen_urls or not isinstance(content, str) or not content.strip():
            continue

        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        title = item.get("title")
        clean_title = title.strip() if isinstance(title, str) else ""
        source_name = f"{clean_title} ({domain})" if clean_title else domain
        score = item.get("score")
        normalized.append(
            {
                "id": _stable_web_id(url),
                "score": float(score) if isinstance(score, (int, float)) else 0.0,
                "payload": {
                    "source_type": "web_search",
                    "source_name": source_name[:300],
                    "source_url": url,
                    "chunk_text": content.strip()[:MAX_RESULT_CONTENT_CHARS],
                    "provider": "tavily",
                    "fetched_at": fetched_at,
                    "untrusted": True,
                },
            }
        )
        seen_urls.add(url)
        if len(normalized) >= max(0, max_results):
            break
    return normalized


def _merge_chunks(kb_chunks: list[dict[str, Any]], web_chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged = list(kb_chunks)
    seen_ids = {str(chunk.get("id")) for chunk in kb_chunks}
    seen_urls = {
        str((chunk.get("payload") or {}).get("source_url"))
        for chunk in kb_chunks
        if (chunk.get("payload") or {}).get("source_url")
    }
    for chunk in web_chunks:
        chunk_id = str(chunk.get("id"))
        source_url = str((chunk.get("payload") or {}).get("source_url") or "")
        if chunk_id in seen_ids or (source_url and source_url in seen_urls):
            continue
        merged.append(chunk)
        seen_ids.add(chunk_id)
        if source_url:
            seen_urls.add(source_url)
    return merged


def _append_step(state: AgentState, detail: str, *, result_count: int, degraded: bool) -> None:
    data = {"result_count": result_count, "degraded": degraded}
    steps = list(state.get("agent_steps") or [])
    steps.append(
        {
            "step": "web_search",
            "detail": detail,
            "data": data,
            "mode": get_agent_mode_from_state(state),
            "step_kind": "retrieval",
        }
    )
    state["agent_steps"] = steps
    try:
        stream_queue = get_stream_queue(get_config())
    except Exception:
        stream_queue = None
    emit_agent_step(
        stream_queue,
        "web_search",
        detail,
        data,
        mode=get_agent_mode_from_state(state),
        step_kind="retrieval",
    )


def web_search_node(state: AgentState) -> AgentState:
    """Search Tavily once, then merge safe normalized results into KB evidence."""
    settings = get_settings()
    state["web_search_used"] = True
    state["web_search_result_count"] = 0
    state["web_search_degraded"] = False
    kb_chunks = list(state.get("retrieved_chunks") or [])
    query_value = state.get("rewritten_query") or state.get("message") or ""
    query = redact_pii(str(query_value))[:MAX_QUERY_CHARS].strip()

    try:
        if not query:
            raise ValueError("empty outbound query")
        with httpx.Client(timeout=settings.rag_web_search_timeout_seconds) as client:
            response = client.post(
                TAVILY_SEARCH_URL,
                headers={"Authorization": f"Bearer {settings.tavily_api_key}"},
                json={
                    "query": query,
                    "max_results": settings.rag_web_search_max_results,
                    "search_depth": "basic",
                    "include_answer": False,
                    "include_raw_content": False,
                },
            )
            response.raise_for_status()
            body = response.json()
        if not isinstance(body, dict):
            raise ValueError("malformed provider response")
        web_chunks = normalize_tavily_results(
            body.get("results"),
            fetched_at=datetime.now(UTC).isoformat(),
            max_results=settings.rag_web_search_max_results,
        )
        if not web_chunks:
            raise ValueError("provider returned no usable results")
        merged = _merge_chunks(kb_chunks, web_chunks)
        result_count = len(merged) - len(kb_chunks)
        state["retrieved_chunks"] = merged
        state["web_search_result_count"] = result_count
        detail = f"Web search added {result_count} external result(s)"
        _append_step(state, detail, result_count=result_count, degraded=False)
        logger.info("web_search_complete", provider="tavily", result_count=result_count)
    except Exception as exc:
        state["retrieved_chunks"] = kb_chunks
        state["web_search_degraded"] = True
        if state.get("web_search_requested", False):
            _append_step(
                state,
                "Requested web search failed; the answer was not generated",
                result_count=0,
                degraded=True,
            )
            logger.warning("web_search_failed", provider="tavily", error_type=type(exc).__name__)
            raise
        _append_step(
            state,
            "Web search unavailable; continuing with knowledge-base evidence",
            result_count=0,
            degraded=True,
        )
        logger.warning("web_search_degraded", provider="tavily", error_type=type(exc).__name__)

    return state
