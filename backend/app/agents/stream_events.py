"""Helpers for streaming status/token events to the chat SSE consumer."""

from __future__ import annotations

import json
import queue
import threading
from typing import Any

STATUS_MESSAGES: dict[str, str] = {
    "gatekeeper": "Checking your question…",
    "planner": "Planning search strategy…",
    "retrieve": "Searching knowledge base…",
    "agent_tools": "Running knowledge tools…",
    "rerank": "Ranking relevant sources…",
    "grade": "Checking evidence quality…",
    "web_search": "Searching trusted public links…",
    "synthesis": "Generating answer…",
    "verify": "Verifying groundedness…",
    "mode_router": "Preparing mode-specific output…",
    "mode_passthrough": "Finalizing response…",
    "triage": "Collecting required incident details…",
    "root_cause": "Analyzing root-cause hypotheses…",
    "fix_plan": "Building remediation plan…",
    "knowledge_gap": "Detecting missing knowledge…",
    "policy_compliance": "Applying policy-only guardrails…",
    "incident_commander": "Composing incident command brief…",
    "onboarding_tutor": "Preparing onboarding lesson…",
    "clarify": "Preparing clarification…",
}


class _StreamEnd:
    """Only the chat route's graph runner puts STREAM_END on the queue; graph nodes never do."""


STREAM_END = _StreamEnd()

SSE_HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
SSE_PING = b": ping\n\n"


class ChatCancelled(Exception):
    """Raised inside the graph when the chat request was stopped or disconnected."""


def get_cancel_event(config: dict | None) -> threading.Event | None:
    if not config:
        return None
    return (config.get("configurable") or {}).get("cancel_event")


def raise_if_cancelled(config: dict | None) -> None:
    event = get_cancel_event(config)
    if event is not None and event.is_set():
        raise ChatCancelled()


def get_stream_queue(config: dict | None) -> queue.Queue | None:
    """Return the stream queue from LangGraph RunnableConfig or invoke config dict."""
    if not config:
        return None
    configurable = config.get("configurable") or {}
    return configurable.get("stream_queue") or configurable.get("token_queue")


def emit_status(stream_queue: queue.Queue | None, stage: str, message: str | None = None) -> None:
    if stream_queue is None:
        return
    stream_queue.put(
        {
            "event": "status",
            "stage": stage,
            "message": message or STATUS_MESSAGES.get(stage, stage),
        }
    )


def emit_agent_step(
    stream_queue: queue.Queue | None,
    step: str,
    detail: str,
    data: dict | None = None,
    *,
    mode: str | None = None,
    step_kind: str | None = None,
) -> None:
    if stream_queue is None:
        return
    stream_queue.put(
        {
            "event": "agent_step",
            "step": step,
            "detail": detail,
            "data": data,
            "mode": mode,
            "step_kind": step_kind,
        }
    )


def emit_answer_reset(stream_queue: queue.Queue | None, pass_number: int) -> None:
    if stream_queue is None:
        return
    stream_queue.put({"event": "answer_reset", "reason": "verify_retry", "pass": pass_number})


def is_status_event(item: Any) -> bool:
    return isinstance(item, dict) and item.get("event") == "status"


def is_agent_step_event(item: Any) -> bool:
    return isinstance(item, dict) and item.get("event") == "agent_step"


def is_answer_reset_event(item: Any) -> bool:
    return isinstance(item, dict) and item.get("event") == "answer_reset"


def is_stream_end(item: Any) -> bool:
    return item is STREAM_END


def format_sse(event_type: str, payload: dict) -> bytes:
    return f"data: {json.dumps({'type': event_type, 'payload': payload})}\n\n".encode("utf-8")
