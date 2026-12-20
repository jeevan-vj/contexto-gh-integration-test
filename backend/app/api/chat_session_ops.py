"""Session message branch/regenerate helpers (J8).

Preparing a regenerate or edit never mutates the session. The replacement or branch edit
is applied by `finalize_turn` only when the new answer completes (STREAM-004).
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.chat_persistence import VISIBLE_IN_HISTORY, EditPlan, TurnIntent
from app.models.db import ChatMessageDB, ChatSession
from app.models.schemas import ChatMessage as ChatMessageSchema


@dataclass(frozen=True)
class PreparedTurn:
    message: str
    history: list[ChatMessageSchema]
    parent_message_id: int | None
    replaces_message_id: int | None = None
    edit_plan: EditPlan | None = None

    @property
    def intent(self) -> TurnIntent:
        return TurnIntent(
            skip_user_message_save=True,
            replaces_message_id=self.replaces_message_id,
            edit_plan=self.edit_plan,
        )


def _ordered_messages(db: Session, session_id: int) -> list[ChatMessageDB]:
    return list(
        db.scalars(
            select(ChatMessageDB)
            .where(
                ChatMessageDB.session_id == session_id,
                ChatMessageDB.parent_message_id.is_(None),
                VISIBLE_IN_HISTORY,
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


def _owned_session(db: Session, session_id: int, user_id: int) -> ChatSession | None:
    return db.scalar(select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user_id))


def _prepare_regenerate(
    db: Session,
    *,
    session_id: int,
    user_id: int,
    assistant_message_id: int,
) -> PreparedTurn | None:
    if _owned_session(db, session_id, user_id) is None:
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
    if assistant not in messages:
        messages = sorted([*messages, assistant], key=lambda m: (m.created_at, m.id))
    user_msg: ChatMessageDB | None = None
    for i, msg in enumerate(messages):
        if msg.id == assistant.id and i > 0 and messages[i - 1].role == "user":
            user_msg = messages[i - 1]
            break
    if user_msg is None:
        return None

    return PreparedTurn(
        message=user_msg.content,
        history=_history_before(messages, user_msg.id),
        parent_message_id=user_msg.parent_message_id,
        replaces_message_id=assistant.id,
    )


def _prepare_edit_branch(
    db: Session,
    *,
    session_id: int,
    user_id: int,
    user_message_id: int,
    new_content: str,
) -> PreparedTurn | None:
    if _owned_session(db, session_id, user_id) is None:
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

    content = new_content.strip()
    return PreparedTurn(
        message=content,
        history=_history_before(_ordered_messages(db, session_id), user_msg.id),
        parent_message_id=user_msg.parent_message_id,
        edit_plan=EditPlan(user_message_id=user_msg.id, new_content=content, cutoff_created_at=user_msg.created_at),
    )
