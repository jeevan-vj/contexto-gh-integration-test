from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user, get_db
from app.logging import get_logger
from app.models.db import ChatMessageDB, ChatSession
from app.models.schemas import (
    ChatSessionDetailOut,
    ChatSessionOut,
    CreateChatSessionRequest,
    UpdateChatSessionRequest,
)
from app.security.tenant import enforce_tenant_access


router = APIRouter(prefix="/api/sessions", tags=["sessions"])
logger = get_logger(__name__)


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
        .options(selectinload(ChatSession.messages))
        .where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    enforce_tenant_access(session.tenant_id, current_user["tenant_ids"])
    return ChatSessionDetailOut.model_validate(session)


@router.patch("/{session_id}", response_model=ChatSessionOut)
def update_session(
    session_id: int,
    payload: UpdateChatSessionRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionOut:
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user["id"])
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    enforce_tenant_access(session.tenant_id, current_user["tenant_ids"])

    session.title = payload.title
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
