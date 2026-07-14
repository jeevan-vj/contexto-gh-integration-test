"""Session message branch/regenerate helpers (J8)."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.db import ChatMessageDB, ChatSession
from app.models.schemas import ChatMessage as ChatMessageSchema


def _ordered_messages(db: Session, session_id: int) -> list[ChatMessageDB]:
    return list(
        db.scalars(
            select(ChatMessageDB)
            .where(
                ChatMessageDB.session_id == session_id,
                ChatMessageDB.parent_message_id.is_(None),
            )
            .order_by(ChatMessageDB.created_at.asc(), ChatMessageDB.id.asc())
        ).all()
    )


def _history_before(messages: list[ChatMessageDB], before_id: int) -> list[ChatMessageSchema]:
    history: list[ChatMessageSchema] = []
    for msg in messages:
        if msg.id == before_id:
            break
        history.append(ChatMessageSchema(role=msg.role, content=msg.content))  # type: ignore[arg-type]
    return history


def _prepare_regenerate(
    db: Session,
    *,
    session_id: int,
    user_id: int,
    assistant_message_id: int,
) -> tuple[str, list[ChatMessageSchema], int | None, bool] | None:
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user_id)
    )
    if not session:
        return None

    assistant = db.scalar(
        select(ChatMessageDB).where(
            ChatMessageDB.id == assistant_message_id,
            ChatMessageDB.session_id == session_id,
            ChatMessageDB.role == "assistant",
        )
    )
    if not assistant:
        return None

    messages = _ordered_messages(db, session_id)
    user_msg: ChatMessageDB | None = None
    for i, msg in enumerate(messages):
        if msg.id == assistant.id and i > 0 and messages[i - 1].role == "user":
            user_msg = messages[i - 1]
            break
    if user_msg is None:
        return None

    history = _history_before(messages, user_msg.id)
    db.delete(assistant)
    db.commit()
    return user_msg.content, history, user_msg.parent_message_id, True


def _prepare_edit_branch(
    db: Session,
    *,
    session_id: int,
    user_id: int,
    user_message_id: int,
    new_content: str,
) -> tuple[str, list[ChatMessageSchema], int | None, bool] | None:
    session = db.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user_id)
    )
    if not session:
        return None

    user_msg = db.scalar(
        select(ChatMessageDB).where(
            ChatMessageDB.id == user_message_id,
            ChatMessageDB.session_id == session_id,
            ChatMessageDB.role == "user",
        )
    )
    if not user_msg:
        return None

    messages = _ordered_messages(db, session_id)
    history = _history_before(messages, user_msg.id)
    user_msg.content = new_content.strip()
    db.execute(
        delete(ChatMessageDB).where(
            ChatMessageDB.session_id == session_id,
            ChatMessageDB.parent_message_id.is_(None),
            ChatMessageDB.id != user_msg.id,
            ChatMessageDB.created_at >= user_msg.created_at,
        )
    )
    db.commit()
    return user_msg.content, history, user_msg.parent_message_id, True
