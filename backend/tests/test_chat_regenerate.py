"""TDD: regenerate and edit message (J8)."""

from datetime import datetime

import pytest
from sqlalchemy.orm import Session

from app.api.chat_session_ops import _prepare_edit_branch, _prepare_regenerate
from app.models.db import ChatMessageDB, ChatSession, Project, Tenant, User


@pytest.fixture
def session_with_exchange(db_session: Session, test_user: User, test_tenant: Tenant, test_project: Project):
    session = ChatSession(
        user_id=test_user.id,
        tenant_id=test_tenant.id,
        project_id=test_project.id,
        title="Test",
    )
    db_session.add(session)
    db_session.commit()
    user_msg = ChatMessageDB(
        session_id=session.id,
        role="user",
        content="What is the refund policy?",
        created_at=datetime.utcnow(),
    )
    asst_msg = ChatMessageDB(
        session_id=session.id,
        role="assistant",
        content="Old answer",
        created_at=datetime.utcnow(),
    )
    db_session.add_all([user_msg, asst_msg])
    db_session.commit()
    db_session.refresh(user_msg)
    db_session.refresh(asst_msg)
    return session, user_msg, asst_msg


class TestPrepareRegenerate:
    def test_returns_user_text_and_history(self, db_session, session_with_exchange, test_user):
        session, user_msg, asst_msg = session_with_exchange
        result = _prepare_regenerate(
            db_session,
            session_id=session.id,
            user_id=test_user.id,
            assistant_message_id=asst_msg.id,
        )
        assert result is not None
        user_text, history, parent_id, skip_user = result
        assert user_text == "What is the refund policy?"
        assert skip_user is True
        assert parent_id is None
        deleted = db_session.get(ChatMessageDB, asst_msg.id)
        assert deleted is None

    def test_missing_assistant_returns_none(self, db_session, session_with_exchange, test_user):
        session, _, _ = session_with_exchange
        assert (
            _prepare_regenerate(
                db_session,
                session_id=session.id,
                user_id=test_user.id,
                assistant_message_id=99999,
            )
            is None
        )


class TestPrepareEditBranch:
    def test_updates_user_and_removes_later_messages(self, db_session, session_with_exchange, test_user):
        session, user_msg, asst_msg = session_with_exchange
        result = _prepare_edit_branch(
            db_session,
            session_id=session.id,
            user_id=test_user.id,
            user_message_id=user_msg.id,
            new_content="Updated refund question?",
        )
        assert result is not None
        user_text, history, parent_id, skip_user = result
        assert user_text == "Updated refund question?"
        assert skip_user is True
        assert db_session.get(ChatMessageDB, asst_msg.id) is None
        updated = db_session.get(ChatMessageDB, user_msg.id)
        assert updated.content == "Updated refund question?"
