from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.db import ChatMessageDB, ChatSession, Project, Tenant, User
from app.security.auth import create_access_token, hash_password


def _create_session(
    db_session: Session,
    test_user: User,
    test_tenant: Tenant,
    test_project: Project,
) -> ChatSession:
    session = ChatSession(
        user_id=test_user.id,
        tenant_id=test_tenant.id,
        project_id=test_project.id,
        title="Performance contract",
    )
    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)
    return session


def _add_messages(db_session: Session, session_id: int, count: int) -> list[ChatMessageDB]:
    start = datetime.utcnow() - timedelta(minutes=count)
    messages = [
        ChatMessageDB(
            session_id=session_id,
            role="user" if index % 2 == 0 else "assistant",
            content=f"message-{index}",
            created_at=start + timedelta(minutes=index),
        )
        for index in range(count)
    ]
    db_session.add_all(messages)
    db_session.commit()
    for message in messages:
        db_session.refresh(message)
    return messages


class TestMessageRunStatus:
    def test_messages_page_returns_status_and_run_id(
        self, client: TestClient, db_session: Session, auth_headers: dict,
        test_user: User, test_tenant: Tenant, test_project: Project,
    ):
        session = _create_session(db_session, test_user, test_tenant, test_project)
        db_session.add_all(
            [
                ChatMessageDB(session_id=session.id, role="user", content="q", run_id="run-1"),
                ChatMessageDB(session_id=session.id, role="assistant", content="partial", status="interrupted",
                              run_id="run-1"),
            ]
        )
        db_session.commit()

        body = client.get(f"/api/sessions/{session.id}/messages", headers=auth_headers).json()

        assert [(m["status"], m["run_id"]) for m in body["messages"]] == [
            ("completed", "run-1"),
            ("interrupted", "run-1"),
        ]

    def test_messages_page_marks_stale_streaming_interrupted(
        self, client: TestClient, db_session: Session, auth_headers: dict,
        test_user: User, test_tenant: Tenant, test_project: Project,
    ):
        session = _create_session(db_session, test_user, test_tenant, test_project)
        stale = ChatMessageDB(session_id=session.id, role="assistant", content="", status="streaming",
                              created_at=datetime.utcnow() - timedelta(hours=1))
        fresh = ChatMessageDB(session_id=session.id, role="assistant", content="", status="streaming",
                              created_at=datetime.utcnow())
        db_session.add_all([stale, fresh])
        db_session.commit()

        body = client.get(f"/api/sessions/{session.id}/messages", headers=auth_headers).json()
        detail = client.get(f"/api/sessions/{session.id}", headers=auth_headers).json()

        assert [m["status"] for m in body["messages"]] == ["interrupted", "streaming"]
        assert [m["status"] for m in detail["messages"]] == ["interrupted", "streaming"]
        db_session.expire_all()
        assert db_session.get(ChatMessageDB, stale.id).status == "interrupted"


class TestSessionMessagesPagination:
    def test_returns_newest_page_then_older_page(
        self,
        client: TestClient,
        db_session: Session,
        auth_headers: dict,
        test_user: User,
        test_tenant: Tenant,
        test_project: Project,
    ):
        session = _create_session(db_session, test_user, test_tenant, test_project)
        messages = _add_messages(db_session, session.id, 5)

        newest = client.get(
            f"/api/sessions/{session.id}/messages?limit=2",
            headers=auth_headers,
        )
        assert newest.status_code == 200
        newest_body = newest.json()
        assert [message["id"] for message in newest_body["messages"]] == [messages[3].id, messages[4].id]
        assert newest_body["has_more"] is True
        assert newest_body["next_before_id"] == messages[3].id

        older = client.get(
            f"/api/sessions/{session.id}/messages?limit=2&before_id={newest_body['next_before_id']}",
            headers=auth_headers,
        )
        assert older.status_code == 200
        older_body = older.json()
        assert [message["id"] for message in older_body["messages"]] == [messages[1].id, messages[2].id]
        assert older_body["has_more"] is True
        assert older_body["next_before_id"] == messages[1].id

    def test_requires_auth_and_hides_other_users_session(
        self,
        client: TestClient,
        db_session: Session,
        test_user: User,
        test_tenant: Tenant,
        test_project: Project,
    ):
        session = _create_session(db_session, test_user, test_tenant, test_project)
        no_auth = client.get(f"/api/sessions/{session.id}/messages")
        assert no_auth.status_code == 401

        other_user = User(email="other@example.com", hashed_password=hash_password("password123"))
        other_user.tenants.append(test_tenant)
        db_session.add(other_user)
        db_session.commit()
        other_headers = {
            "Authorization": "Bearer "
            + create_access_token(
                subject=other_user.email,
                user_id=other_user.id,
                tenant_ids=[test_tenant.id],
            )
        }
        hidden = client.get(f"/api/sessions/{session.id}/messages", headers=other_headers)
        assert hidden.status_code == 404

    def test_clamps_maximum_limit_and_rejects_invalid_limit(
        self,
        client: TestClient,
        db_session: Session,
        auth_headers: dict,
        test_user: User,
        test_tenant: Tenant,
        test_project: Project,
    ):
        session = _create_session(db_session, test_user, test_tenant, test_project)
        _add_messages(db_session, session.id, 101)

        clamped = client.get(f"/api/sessions/{session.id}/messages?limit=999", headers=auth_headers)
        assert clamped.status_code == 200
        assert len(clamped.json()["messages"]) == 100
        assert clamped.json()["has_more"] is True

        invalid = client.get(f"/api/sessions/{session.id}/messages?limit=0", headers=auth_headers)
        assert invalid.status_code == 422

    def test_rejects_cursor_from_another_session(
        self,
        client: TestClient,
        db_session: Session,
        auth_headers: dict,
        test_user: User,
        test_tenant: Tenant,
        test_project: Project,
    ):
        session = _create_session(db_session, test_user, test_tenant, test_project)
        other_session = _create_session(db_session, test_user, test_tenant, test_project)
        cursor_message = _add_messages(db_session, other_session.id, 1)[0]

        response = client.get(
            f"/api/sessions/{session.id}/messages?before_id={cursor_message.id}",
            headers=auth_headers,
        )
        assert response.status_code == 404
