"""Chat turn persistence: a placeholder at start, then exactly one terminal write (STREAM-004).

Terminal writes open their own session on the request session's engine, so they still
succeed after the request-scoped session has closed (disconnect, Stop, generator close).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.ingestion.chat_ingest import enqueue_conversation_memory
from app.logging import get_logger
from app.models.db import ChatMessageDB, ChatSession
from app.timeutil import utc_now_naive

logger = get_logger(__name__)

TerminalStatus = Literal["completed", "interrupted", "failed"]

VISIBLE_IN_HISTORY = or_(ChatMessageDB.role == "user", ChatMessageDB.status == "completed")


@dataclass(frozen=True)
class EditPlan:
    user_message_id: int
    new_content: str
    cutoff_created_at: datetime


@dataclass(frozen=True)
class TurnIntent:
    """Server-derived turn shape: plain turn, regenerate, or edit."""

    skip_user_message_save: bool = False
    replaces_message_id: int | None = None
    edit_plan: EditPlan | None = None


@dataclass(frozen=True)
class TurnRecord:
    run_id: str
    session_id: int
    user_message_id: int | None
    assistant_message_id: int
    user_created_at: datetime | None
    bind: Any
    intent: TurnIntent

    @property
    def replacing(self) -> bool:
        return self.intent.replaces_message_id is not None or self.intent.edit_plan is not None


def start_turn(
    db: Session,
    *,
    run_id: str,
    session_id: int,
    user_id: int,
    user_message: str,
    parent_message_id: int | None,
    attachments_json: str | None,
    model_id: str | None,
    intent: TurnIntent,
) -> TurnRecord | None:
    session = db.scalar(select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user_id))
    if session is None:
        logger.warning("chat_session_not_found", session_id=session_id)
        return None
    user_msg = None
    if not intent.skip_user_message_save:
        user_msg = ChatMessageDB(
            session_id=session_id,
            role="user",
            content=user_message,
            parent_message_id=parent_message_id,
            attachments_json=attachments_json,
            run_id=run_id,
        )
        db.add(user_msg)
    placeholder = ChatMessageDB(
        session_id=session_id,
        role="assistant",
        content="",
        status="streaming",
        parent_message_id=parent_message_id,
        model_id=model_id,
        run_id=run_id,
    )
    db.add(placeholder)
    if session.title == "New Chat" and user_message:
        session.title = user_message[:50] + ("..." if len(user_message) > 50 else "")
    session.updated_at = utc_now_naive()
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    if user_msg is not None:
        db.refresh(user_msg)
    db.refresh(placeholder)
    return TurnRecord(
        run_id=run_id,
        session_id=session_id,
        user_message_id=user_msg.id if user_msg is not None else None,
        assistant_message_id=placeholder.id,
        user_created_at=user_msg.created_at if user_msg is not None else None,
        bind=db.get_bind(),
        intent=intent,
    )


def finalize_turn(
    turn: TurnRecord,
    *,
    status: TerminalStatus,
    content: str,
    citations_json: str | None = None,
    confidence: float | None = None,
    node_timings_json: str | None = None,
    agent_trace_json: str | None = None,
) -> dict | None:
    """Write the single terminal state. Returns persistence fields for `done`, or None when discarded."""
    db = Session(bind=turn.bind, autoflush=False)
    try:
        placeholder = db.get(ChatMessageDB, turn.assistant_message_id)
        if placeholder is None or placeholder.status != "streaming":
            return None
        if status != "completed" and turn.replacing:
            db.delete(placeholder)
            db.commit()
            logger.info("chat_turn_discarded", run_id=turn.run_id, status=status)
            return None
        placeholder.status = status
        placeholder.content = content
        placeholder.citations_json = citations_json
        placeholder.confidence = confidence
        placeholder.node_timings_json = node_timings_json
        placeholder.agent_trace_json = agent_trace_json
        if status == "completed" and turn.intent.replaces_message_id is not None:
            old = db.get(ChatMessageDB, turn.intent.replaces_message_id)
            if old is not None and old.session_id == placeholder.session_id:
                db.delete(old)
        if status == "completed" and turn.intent.edit_plan is not None:
            _apply_edit_plan(db, placeholder, turn.intent.edit_plan)
        session = db.get(ChatSession, placeholder.session_id)
        session.updated_at = utc_now_naive()
        db.commit()
        db.refresh(placeholder)
        db.refresh(session)
        logger.info("chat_turn_finalized", run_id=turn.run_id, status=status)
        if (
            status == "completed"
            and session.task_id is not None
            and (session.scope_mode or "scoped") == "scoped"
            and session.tenant_id is not None
        ):
            # Auto task-scoped conversation memory (ADR-0007). Off the request path; never blocks the turn.
            enqueue_conversation_memory(session.id, int(session.tenant_id))
        return {
            "user_message_id": turn.user_message_id,
            "assistant_message_id": placeholder.id,
            "user_created_at": turn.user_created_at,
            "assistant_created_at": placeholder.created_at,
            "session": {
                "id": session.id,
                "title": session.title,
                "updated_at": session.updated_at,
                "is_resolved": session.is_resolved,
                "scope_mode": session.scope_mode or "scoped",
            },
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _apply_edit_plan(db: Session, placeholder: ChatMessageDB, plan: EditPlan) -> None:
    user_msg = db.get(ChatMessageDB, plan.user_message_id)
    if user_msg is None or user_msg.session_id != placeholder.session_id:
        return
    user_msg.content = plan.new_content
    db.execute(
        delete(ChatMessageDB).where(
            ChatMessageDB.session_id == placeholder.session_id,
            ChatMessageDB.parent_message_id.is_(None),
            ChatMessageDB.id.notin_([user_msg.id, placeholder.id]),
            ChatMessageDB.created_at >= plan.cutoff_created_at,
        )
    )
