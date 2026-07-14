import json
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user, get_db
from app.logging import get_logger
from app.ingestion.chat_ingest import vectorize_resolved_chat
from app.models.db import ChatMessageDB, ChatSession
from app.models.schemas import (
    ChatSessionDetailOut,
    ChatSessionOut,
    Citation,
    CreateChatSessionRequest,
    UpdateChatSessionRequest,
    ThreadOut,
    ChatMessageOut,
)
from sqlalchemy import func, orm
from app.security.tenant import enforce_tenant_access


router = APIRouter(prefix="/api/sessions", tags=["sessions"])
logger = get_logger(__name__)


def _message_to_out(msg: ChatMessageDB, reply_count: int = 0) -> ChatMessageOut:
    citations: list[Citation] = []
    if msg.citations_json:
        try:
            raw = json.loads(msg.citations_json)
            citations = [Citation.model_validate(c) for c in raw if isinstance(c, dict)]
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    agent_steps: list[dict] = []
    verification: dict | None = None
    agent_mode: str | None = None
    mode_summary: dict | None = None
    if msg.agent_trace_json:
        try:
            trace = json.loads(msg.agent_trace_json)
            if isinstance(trace, dict):
                if isinstance(trace.get("agent_mode"), str):
                    agent_mode = trace["agent_mode"]
                if isinstance(trace.get("mode_summary"), dict):
                    mode_summary = trace["mode_summary"]
                if isinstance(trace.get("agent_steps"), list):
                    agent_steps = [step for step in trace["agent_steps"] if isinstance(step, dict)]
                if isinstance(trace.get("verification"), dict):
                    verification = trace["verification"]
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    return ChatMessageOut(
        id=msg.id,
        role=msg.role,  # type: ignore[arg-type]
        content=msg.content,
        created_at=msg.created_at,
        parent_message_id=msg.parent_message_id,
        reply_count=reply_count,
        attachments=msg.attachments,
        citations=citations,
        confidence=msg.confidence,
        model_id=msg.model_id,
        agent_mode=agent_mode,
        mode_summary=mode_summary,
        agent_steps=agent_steps,
        verification=verification,
    )


@router.post("", response_model=ChatSessionOut, status_code=status.HTTP_201_CREATED)
def create_session(
    payload: CreateChatSessionRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionOut:
    enforce_tenant_access(payload.tenant_id, current_user["tenant_ids"])

    session = ChatSession(
        user_id=current_user["id"],
        tenant_id=payload.tenant_id,
        project_id=payload.project_id,
        title=payload.title,
    )
    db.add(session)
    db.commit()
    db.refresh(session)

    logger.info("chat_session_created", session_id=session.id, tenant_id=payload.tenant_id)
    return ChatSessionOut.model_validate(session)


@router.get("", response_model=list[ChatSessionOut])
def list_sessions(
    tenant_id: int,
    project_id: int | None = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ChatSessionOut]:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])

    query = select(ChatSession).where(
        ChatSession.user_id == current_user["id"],
        ChatSession.tenant_id == tenant_id,
    )
    if project_id is not None:
        query = query.where(ChatSession.project_id == project_id)

    query = query.order_by(ChatSession.updated_at.desc())
    sessions = db.scalars(query).all()

    return [ChatSessionOut.model_validate(s) for s in sessions]


@router.get("/{session_id}", response_model=ChatSessionDetailOut)
def get_session(
    session_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionDetailOut:
    session = db.scalar(
        select(ChatSession)
        .where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    enforce_tenant_access(session.tenant_id, current_user["tenant_ids"])
    
    # Use a scalar subquery to count replies per message (avoids self-join issue)
    reply_alias = orm.aliased(ChatMessageDB)
    reply_count_subq = (
        select(func.count(reply_alias.id))
        .where(reply_alias.parent_message_id == ChatMessageDB.id)
        .correlate(ChatMessageDB)
        .scalar_subquery()
        .label("reply_count")
    )

    messages_query = (
        select(ChatMessageDB, reply_count_subq)
        .where(
            ChatMessageDB.session_id == session_id,
            ChatMessageDB.parent_message_id.is_(None)
        )
        .order_by(ChatMessageDB.created_at)
    )
    
    messages_with_counts = db.execute(messages_query).all()
    
    message_outs = []
    for msg, count in messages_with_counts:
        message_outs.append(_message_to_out(msg, reply_count=count or 0))
        
    session_out = ChatSessionDetailOut.model_validate(session)
    session_out.messages = message_outs
    
    return session_out


@router.patch("/{session_id}", response_model=ChatSessionOut)
def update_session(
    session_id: int,
    payload: UpdateChatSessionRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionOut:
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    enforce_tenant_access(session.tenant_id, current_user["tenant_ids"])

    if payload.title is not None:
        session.title = payload.title

    if payload.is_resolved is not None:
        was_resolved = session.is_resolved
        session.is_resolved = payload.is_resolved
        if payload.is_resolved and not was_resolved:
            background_tasks.add_task(vectorize_resolved_chat, session.id, session.tenant_id)

    if payload.title is None and payload.is_resolved is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields provided to update")

    session.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(session)

    logger.info("chat_session_updated", session_id=session_id)
    return ChatSessionOut.model_validate(session)


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    enforce_tenant_access(session.tenant_id, current_user["tenant_ids"])

    db.delete(session)
    db.commit()
    logger.info("chat_session_deleted", session_id=session_id)


@router.get("/{session_id}/messages/{message_id}/thread", response_model=ThreadOut)
def get_thread(
    session_id: int,
    message_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ThreadOut:
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    enforce_tenant_access(session.tenant_id, current_user["tenant_ids"])

    parent_message = db.scalar(
        select(ChatMessageDB).where(
            ChatMessageDB.id == message_id,
            ChatMessageDB.session_id == session_id
        )
    )
    if not parent_message:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")

    replies = db.scalars(
        select(ChatMessageDB)
        .where(
            ChatMessageDB.session_id == session_id,
            ChatMessageDB.parent_message_id == message_id
        )
        .order_by(ChatMessageDB.created_at)
    ).all()

    return ThreadOut(
        parent_message=_message_to_out(parent_message),
        replies=[_message_to_out(reply) for reply in replies],
    )
