"""TDD: regenerate and edit message (J8), durable under failure (STREAM-004)."""

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.chat_session_ops import _prepare_edit_branch, _prepare_regenerate
from app.models.db import ChatMessageDB, ChatSession, Project, Tenant, User
from app.security.auth import create_access_token, hash_password
from tests.streaming_helpers import parse_sse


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
    now = datetime.utcnow()
    user_msg = ChatMessageDB(
        session_id=session.id,
        role="user",
        content="What is the refund policy?",
        created_at=now - timedelta(seconds=2),
    )
    asst_msg = ChatMessageDB(
        session_id=session.id,
        role="assistant",
        content="Old answer",
        created_at=now - timedelta(seconds=1),
    )
    db_session.add_all([user_msg, asst_msg])
    db_session.commit()
    db_session.refresh(user_msg)
    db_session.refresh(asst_msg)
    return session, user_msg, asst_msg


def _contents(db: Session, session_id: int) -> list[tuple[str, str, str]]:
    db.expire_all()
    rows = db.scalars(
        select(ChatMessageDB)
        .where(ChatMessageDB.session_id == session_id)
        .order_by(ChatMessageDB.created_at, ChatMessageDB.id)
    ).all()
    return [(r.role, r.content, r.status) for r in rows]


class _Graph:
    def __init__(self, answer: str | None = None, error: bool = False) -> None:
        self.answer = answer
        self.error = error

    def invoke(self, _input, config):
        if self.error:
            config["configurable"]["stream_queue"].put("Half a new answer ")
            return {"error_node": "synthesis", "final_answer": {}}
        config["configurable"]["stream_queue"].put(self.answer)
        return {"final_answer": {"answer": self.answer, "confidence": 0.9, "citations": []}}


def _chat(client: TestClient, headers: dict, session: ChatSession, **extra) -> list[dict]:
    body = {"message": "What is the refund policy?", "tenant_id": session.tenant_id,
            "project_id": session.project_id, "session_id": session.id, **extra}
    response = client.post("/api/chat", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return parse_sse(response.content)


class TestPrepareRegenerate:
    def test_returns_user_text_and_history_without_deleting(self, db_session, session_with_exchange, test_user):
        session, user_msg, asst_msg = session_with_exchange
        prepared = _prepare_regenerate(
            db_session,
            session_id=session.id,
            user_id=test_user.id,
            assistant_message_id=asst_msg.id,
        )
        assert prepared is not None
        assert prepared.message == "What is the refund policy?"
        assert prepared.parent_message_id is None
        assert prepared.replaces_message_id == asst_msg.id
        assert db_session.get(ChatMessageDB, asst_msg.id) is not None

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
    def test_returns_edit_plan_without_mutating(self, db_session, session_with_exchange, test_user):
        session, user_msg, asst_msg = session_with_exchange
        prepared = _prepare_edit_branch(
            db_session,
            session_id=session.id,
            user_id=test_user.id,
            user_message_id=user_msg.id,
            new_content="Updated refund question?",
        )
        assert prepared is not None
        assert prepared.message == "Updated refund question?"
        assert prepared.edit_plan.user_message_id == user_msg.id
        assert db_session.get(ChatMessageDB, asst_msg.id) is not None
        assert db_session.get(ChatMessageDB, user_msg.id).content == "What is the refund policy?"


class TestDurableRegenerateAndEdit:
    @patch("app.api.chat.get_graph")
    def test_regenerate_success_replaces_old_answer(
        self, mock_graph, client, auth_headers, db_session, session_with_exchange
    ):
        session, _, asst_msg = session_with_exchange
        mock_graph.return_value = _Graph("New answer")

        frames = _chat(client, auth_headers, session, regenerate_assistant_message_id=asst_msg.id)

        assert frames[-1]["type"] == "done"
        assert _contents(db_session, session.id) == [
            ("user", "What is the refund policy?", "completed"),
            ("assistant", "New answer", "completed"),
        ]

    @patch("app.api.chat.get_graph")
    def test_regenerate_failure_keeps_old_answer(
        self, mock_graph, client, auth_headers, db_session, session_with_exchange
    ):
        session, _, asst_msg = session_with_exchange
        mock_graph.return_value = _Graph(error=True)

        frames = _chat(client, auth_headers, session, regenerate_assistant_message_id=asst_msg.id)

        assert frames[-1]["type"] == "error"
        assert _contents(db_session, session.id) == [
            ("user", "What is the refund policy?", "completed"),
            ("assistant", "Old answer", "completed"),
        ]

    @patch("app.api.chat.get_graph")
    def test_edit_success_applies_branch(self, mock_graph, client, auth_headers, db_session, session_with_exchange):
        session, user_msg, _ = session_with_exchange
        mock_graph.return_value = _Graph("Edited answer")

        _chat(client, auth_headers, session, message="Updated refund question?", edit_user_message_id=user_msg.id)

        assert _contents(db_session, session.id) == [
            ("user", "Updated refund question?", "completed"),
            ("assistant", "Edited answer", "completed"),
        ]

    @patch("app.api.chat.get_graph")
    def test_edit_failure_keeps_original_branch(
        self, mock_graph, client, auth_headers, db_session, session_with_exchange
    ):
        session, user_msg, _ = session_with_exchange
        mock_graph.return_value = _Graph(error=True)

        _chat(client, auth_headers, session, message="Updated refund question?", edit_user_message_id=user_msg.id)

        assert _contents(db_session, session.id) == [
            ("user", "What is the refund policy?", "completed"),
            ("assistant", "Old answer", "completed"),
        ]

    @patch("app.api.chat.get_graph")
    def test_retry_regenerates_failed_answer(
        self, mock_graph, client, auth_headers, db_session, session_with_exchange
    ):
        session, _, asst_msg = session_with_exchange
        asst_msg.status = "failed"
        asst_msg.content = "Half"
        db_session.commit()
        mock_graph.return_value = _Graph("Recovered answer")

        frames = _chat(client, auth_headers, session, regenerate_assistant_message_id=asst_msg.id)

        assert frames[-1]["type"] == "done"
        assert _contents(db_session, session.id) == [
            ("user", "What is the refund policy?", "completed"),
            ("assistant", "Recovered answer", "completed"),
        ]

    @patch("app.api.chat.get_graph")
    def test_cannot_regenerate_foreign_session_message(
        self, mock_graph, client, db_session, session_with_exchange, test_tenant
    ):
        session, _, asst_msg = session_with_exchange
        intruder = User(email="intruder@example.com", hashed_password=hash_password("password123"))
        intruder.tenants.append(test_tenant)
        db_session.add(intruder)
        db_session.commit()
        token = create_access_token(subject=intruder.email, user_id=intruder.id, tenant_ids=[test_tenant.id])
        headers = {"Authorization": f"Bearer {token}"}

        response = client.post(
            "/api/chat",
            json={"message": "x y z", "tenant_id": session.tenant_id, "session_id": session.id,
                  "regenerate_assistant_message_id": asst_msg.id},
            headers=headers,
        )

        assert response.status_code == 404
        mock_graph.return_value.invoke.assert_not_called()
        assert db_session.get(ChatMessageDB, asst_msg.id) is not None
