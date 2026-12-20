"""Reattach to and cancel chat runs (STREAM-008).

A run is authorized through its assistant row: the caller must own the row's session and still have
access to its tenant (and project, for project-bound API keys). Unknown and foreign runs both return 404.
"""

from __future__ import annotations

import json
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.stream_events import SSE_HEADERS, format_sse
from app.api.deps import get_db
from app.api.deps_chat_auth import get_chat_principal
from app.chat_runs.event_log import RunEventLog, get_run_event_log
from app.chat_runs.manager import run_registry
from app.chat_runs.stream import tail_run
from app.config import get_settings
from app.models.db import ChatMessageDB, ChatSession

router = APIRouter(prefix="/api/chat/runs", tags=["chat"])


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")


def _authorized_run_row(db: Session, run_id: str, principal: dict) -> ChatMessageDB:
    row = db.scalar(select(ChatMessageDB).where(ChatMessageDB.run_id == run_id, ChatMessageDB.role == "assistant"))
    if row is None:
        raise _not_found()
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == row.session_id, ChatSession.user_id == principal["id"])
    )
    if session is None:
        raise _not_found()
    if (session.scope_mode or "scoped") == "all_authorized":
        if principal.get("auth_type") == "api_key":
            raise _not_found()
    else:
        if session.tenant_id not in (principal.get("tenant_ids") or []):
            raise _not_found()
        bound_project = principal.get("api_key_project_id")
        if bound_project is not None and session.project_id != bound_project:
            raise _not_found()
    return row


def _trace(row: ChatMessageDB) -> dict:
    try:
        trace = json.loads(row.agent_trace_json or "{}")
    except (TypeError, ValueError):
        return {}
    return trace if isinstance(trace, dict) else {}


def _row_frames(db: Session, row: ChatMessageDB) -> list[bytes]:
    """Replay a run whose log is gone from its persisted row: one snapshot plus the terminal frame."""
    if row.status == "streaming":
        row.status = "interrupted"
        row.agent_trace_json = json.dumps({"interrupt_reason": "server_restart"})
        db.commit()
    trace = _trace(row)
    try:
        citations = json.loads(row.citations_json) if row.citations_json else []
    except (TypeError, ValueError):
        citations = []
    frames = [format_sse("snapshot", {"content": row.content, "status": row.status, "citations": citations})]
    if row.status == "completed":
        frames.append(
            format_sse(
                "done",
                {
                    "answer": row.content,
                    "confidence": row.confidence,
                    "answer_revised": trace.get("answer_revised") is True,
                    "run_id": row.run_id,
                    "assistant_message_id": row.id,
                },
            )
        )
    elif row.status == "failed":
        frames.append(
            format_sse(
                "error",
                {
                    "code": trace.get("error_code") or "STREAM_FAILED",
                    "message": "The answer failed before it completed.",
                    "retryable": True,
                },
            )
        )
    else:
        frames.append(format_sse("run_interrupted", {"reason": trace.get("interrupt_reason") or "disconnect_timeout"}))
    return frames


async def _log_is_live(log: RunEventLog, run_id: str, row: ChatMessageDB) -> bool:
    if run_registry.is_running(run_id):
        return True
    last_activity = await log.last_activity(run_id)
    if last_activity is None:
        return False
    if row.status != "streaming" or await log.is_terminal(run_id):
        return True
    return time.time() - last_activity <= get_settings().chat_run_stale_seconds


async def _iter_frames(frames: list[bytes]):
    for frame in frames:
        yield frame


def _cursor(after: int | None, last_event_id: str | None) -> int:
    if after is not None:
        return after
    try:
        return max(int(last_event_id or 0), 0)
    except ValueError:
        return 0


@router.get("/{run_id}/events")
async def reattach_chat_run(
    run_id: str,
    after: int | None = Query(default=None, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    principal: dict = Depends(get_chat_principal),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    row = _authorized_run_row(db, run_id, principal)
    log = get_run_event_log()
    if await _log_is_live(log, run_id, row):
        body = tail_run(log, run_id, _cursor(after, last_event_id), heartbeat_seconds=get_settings().chat_sse_heartbeat_seconds)
    else:
        body = _iter_frames(_row_frames(db, row))
    return StreamingResponse(body, media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/{run_id}/cancel", status_code=status.HTTP_202_ACCEPTED)
async def cancel_chat_run(
    run_id: str,
    principal: dict = Depends(get_chat_principal),
    db: Session = Depends(get_db),
) -> dict:
    _authorized_run_row(db, run_id, principal)
    await get_run_event_log().request_cancel(run_id)
    return {"run_id": run_id, "status": "cancelling"}
