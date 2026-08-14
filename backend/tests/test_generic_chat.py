"""GC1: Generic chat across all authorized workspaces."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.db import ApiKey, Project, Tenant, User
from app.security.api_keys import generate_api_key
from app.security.query_scope import balance_chunks_by_tenant, filter_chunks_to_authorized


@pytest.fixture
def second_tenant(db_session: Session, test_user: User) -> Tenant:
    tenant = Tenant(name="Second Authorized Tenant")
    db_session.add(tenant)
    db_session.flush()
    test_user.tenants.append(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


class TestGenericChatContract:
    @patch("app.api.chat.get_graph")
    def test_all_authorized_passes_multi_tenant_scope(
        self,
        mock_compile,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        second_tenant: Tenant,
        other_tenant: Tenant,
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "prod url?",
            "scope_mode": "all_authorized",
            "needs_clarification": False,
            "final_answer": {
                "answer": "Different URLs per customer",
                "confidence": 0.9,
                "citations": [
                    {
                        "source_name": "runbook.md",
                        "source_type": "document",
                        "snippet": "prod url https://a.example",
                        "tenant_id": test_tenant.id,
                        "tenant_name": test_tenant.name,
                    }
                ],
            },
        }

        response = client.post(
            "/api/chat",
            json={
                "message": "What's the prod URL of Awesome Application?",
                "scope_mode": "all_authorized",
            },
            headers=auth_headers,
        )
        assert response.status_code == 200
        invoke_input = mock_graph.invoke.call_args.args[0]
        assert invoke_input["scope_mode"] == "all_authorized"
        assert sorted(invoke_input["authorized_tenant_ids"]) == sorted(
            [test_tenant.id, second_tenant.id]
        )
        assert other_tenant.id not in invoke_input["authorized_tenant_ids"]
        assert invoke_input["tenant_id"] is None
        assert invoke_input["project_id"] is None

    def test_all_authorized_rejects_attachments(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        response = client.post(
            "/api/chat",
            json={
                "message": "What is the URL?",
                "scope_mode": "all_authorized",
                "attachments": [
                    {
                        "url": "/uploads/x.txt",
                        "filename": "x.txt",
                        "content_type": "text/plain",
                    }
                ],
            },
            headers=auth_headers,
        )
        assert response.status_code == 422

    def test_all_authorized_rejects_tenant_id(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        response = client.post(
            "/api/chat",
            json={
                "message": "What is the URL?",
                "scope_mode": "all_authorized",
                "tenant_id": test_tenant.id,
            },
            headers=auth_headers,
        )
        assert response.status_code == 422

    def test_api_key_cannot_use_all_authorized(
        self,
        client: TestClient,
        db_session: Session,
        test_user: User,
        test_tenant: Tenant,
    ):
        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(
            ApiKey(
                tenant_id=test_tenant.id,
                user_id=test_user.id,
                name="chat-api-key",
                key_hash=key_hash,
                key_prefix=key_prefix,
            )
        )
        db_session.commit()

        response = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {full_key}"},
            json={"message": "What is the URL?", "scope_mode": "all_authorized"},
        )
        assert response.status_code == 403

    def test_zero_memberships_forbidden(
        self,
        client: TestClient,
        db_session: Session,
        auth_headers: dict,
        test_user: User,
        test_tenant: Tenant,
    ):
        # Remove memberships for this user.
        test_user.tenants.clear()
        db_session.commit()

        response = client.post(
            "/api/chat",
            json={"message": "What is the URL?", "scope_mode": "all_authorized"},
            headers=auth_headers,
        )
        assert response.status_code == 403

    def test_revoked_membership_excluded_on_next_turn(
        self,
        client: TestClient,
        db_session: Session,
        auth_headers: dict,
        test_user: User,
        test_tenant: Tenant,
        second_tenant: Tenant,
    ):
        with patch("app.api.chat.get_graph") as mock_compile:
            mock_graph = MagicMock()
            mock_compile.return_value = mock_graph
            mock_graph.invoke.return_value = {
                "message": "url?",
                "scope_mode": "all_authorized",
                "needs_clarification": False,
                "final_answer": {"answer": "ok", "confidence": 0.5, "citations": []},
            }

            first = client.post(
                "/api/chat",
                json={"message": "What is the URL?", "scope_mode": "all_authorized"},
                headers=auth_headers,
            )
            assert first.status_code == 200
            first_ids = mock_graph.invoke.call_args.args[0]["authorized_tenant_ids"]
            assert second_tenant.id in first_ids

            test_user.tenants.remove(second_tenant)
            db_session.commit()

            second = client.post(
                "/api/chat",
                json={"message": "What is the URL again?", "scope_mode": "all_authorized"},
                headers=auth_headers,
            )
            assert second.status_code == 200
            second_ids = mock_graph.invoke.call_args.args[0]["authorized_tenant_ids"]
            assert second_tenant.id not in second_ids
            assert test_tenant.id in second_ids


class TestGenericSessions:
    def test_create_and_list_generic_sessions(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        created = client.post(
            "/api/sessions",
            json={"scope_mode": "all_authorized", "title": "Generic Chat"},
            headers=auth_headers,
        )
        assert created.status_code == 201
        body = created.json()
        assert body["scope_mode"] == "all_authorized"
        assert body["tenant_id"] is None

        listed = client.get(
            "/api/sessions?scope_mode=all_authorized",
            headers=auth_headers,
        )
        assert listed.status_code == 200
        assert any(s["id"] == body["id"] for s in listed.json())

        scoped_list = client.get(
            f"/api/sessions?tenant_id={test_tenant.id}&scope_mode=scoped",
            headers=auth_headers,
        )
        assert scoped_list.status_code == 200
        assert all(s["id"] != body["id"] for s in scoped_list.json())

    def test_generic_session_cannot_resolve(
        self, client: TestClient, auth_headers: dict
    ):
        created = client.post(
            "/api/sessions",
            json={"scope_mode": "all_authorized", "title": "Generic Chat"},
            headers=auth_headers,
        ).json()
        response = client.patch(
            f"/api/sessions/{created['id']}",
            json={"is_resolved": True},
            headers=auth_headers,
        )
        assert response.status_code == 422

    def test_scoped_session_still_works(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project
    ):
        created = client.post(
            "/api/sessions",
            json={
                "scope_mode": "scoped",
                "tenant_id": test_tenant.id,
                "project_id": test_project.id,
                "title": "Scoped",
            },
            headers=auth_headers,
        )
        assert created.status_code == 201
        assert created.json()["scope_mode"] == "scoped"
        assert created.json()["tenant_id"] == test_tenant.id


class TestQueryScopeHelpers:
    def test_filter_chunks_drops_unauthorized_tenant(self):
        chunks = [
            {"id": "1", "payload": {"tenant_id": "1"}},
            {"id": "2", "payload": {"tenant_id": "99"}},
        ]
        filtered = filter_chunks_to_authorized(chunks, [1])
        assert [c["id"] for c in filtered] == ["1"]

    def test_balance_chunks_by_tenant(self):
        chunks = [
            {"id": "a1", "score": 0.9, "payload": {"tenant_id": "1"}},
            {"id": "a2", "score": 0.8, "payload": {"tenant_id": "1"}},
            {"id": "a3", "score": 0.7, "payload": {"tenant_id": "1"}},
            {"id": "b1", "score": 0.6, "payload": {"tenant_id": "2"}},
            {"id": "b2", "score": 0.5, "payload": {"tenant_id": "2"}},
        ]
        balanced = balance_chunks_by_tenant(chunks, limit=4)
        tenant_ids = [c["payload"]["tenant_id"] for c in balanced]
        assert tenant_ids.count("1") == 2
        assert tenant_ids.count("2") == 2


class TestSearchChunksMultiTenant:
    @patch("app.vectordb.search.get_settings")
    @patch("app.vectordb.search.get_qdrant_client")
    def test_match_any_filter_and_post_filter(self, mock_get_client, mock_get_settings):
        from app.vectordb.search import search_chunks

        settings = MagicMock()
        settings.rag_hybrid_search_enabled = False
        settings.rag_top_k = 5
        settings.rag_score_threshold = 0.0
        settings.qdrant_collection = "test_coll"
        mock_get_settings.return_value = settings

        point_ok = MagicMock()
        point_ok.score = 0.9
        point_ok.id = "1"
        point_ok.payload = {"tenant_id": "1", "chunk_text": "ok"}

        point_leak = MagicMock()
        point_leak.score = 0.95
        point_leak.id = "2"
        point_leak.payload = {"tenant_id": "99", "chunk_text": "leak"}

        result = MagicMock()
        result.points = [point_ok, point_leak]
        client = MagicMock()
        client.query_points.return_value = result
        mock_get_client.return_value = client

        items = search_chunks(
            query_vector=[0.1] * 8,
            tenant_ids=[1, 2],
            limit=5,
            score_threshold=0.0,
        )
        assert [i["id"] for i in items] == ["1"]

        call_kwargs = client.query_points.call_args.kwargs
        query_filter = call_kwargs["query_filter"]
        condition = query_filter.must[0]
        assert condition.key == "tenant_id"
