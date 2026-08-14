"""API tests for personal briefings."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.db import BriefingDefinition, BriefingRun, Project, Tenant, User


def _create_payload(tenant_id: int, project_id: int, **overrides):
    payload = {
        "tenant_id": tenant_id,
        "name": "Morning ShopMax",
        "briefing_type": "morning_focus",
        "project_ids": [project_id],
        "schedule_time": "08:00",
        "timezone": "Pacific/Auckland",
        "enabled": True,
    }
    payload.update(overrides)
    return payload


class TestBriefingApi:
    def test_create_list_and_get(
        self,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        test_project: Project,
    ):
        create = client.post(
            "/api/briefings",
            headers=auth_headers,
            json=_create_payload(test_tenant.id, test_project.id),
        )
        assert create.status_code == 200, create.text
        body = create.json()
        assert body["briefing_type"] == "morning_focus"
        assert body["project_ids"] == [test_project.id]
        assert body["next_run_at"] is not None

        listed = client.get(f"/api/briefings?tenant_id={test_tenant.id}", headers=auth_headers)
        assert listed.status_code == 200
        assert len(listed.json()) == 1

        got = client.get(f"/api/briefings/{body['id']}", headers=auth_headers)
        assert got.status_code == 200
        assert got.json()["name"] == "Morning ShopMax"

    def test_invalid_timezone_422(
        self,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        test_project: Project,
    ):
        resp = client.post(
            "/api/briefings",
            headers=auth_headers,
            json=_create_payload(test_tenant.id, test_project.id, timezone="Not/AZone"),
        )
        assert resp.status_code == 422

    def test_invalid_project_422(
        self,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
    ):
        resp = client.post(
            "/api/briefings",
            headers=auth_headers,
            json=_create_payload(test_tenant.id, 999999),
        )
        assert resp.status_code == 422

    def test_requires_auth(self, client: TestClient, test_tenant: Tenant, test_project: Project):
        resp = client.post(
            "/api/briefings",
            json=_create_payload(test_tenant.id, test_project.id),
        )
        assert resp.status_code == 401

    def test_cross_tenant_forbidden(
        self,
        client: TestClient,
        auth_headers: dict,
        db_session: Session,
        test_project: Project,
    ):
        other = Tenant(name="Other Tenant Brief")
        db_session.add(other)
        db_session.commit()
        db_session.refresh(other)
        resp = client.post(
            "/api/briefings",
            headers=auth_headers,
            json=_create_payload(other.id, test_project.id),
        )
        assert resp.status_code == 403

    def test_identity_upsert_and_list(
        self,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
    ):
        put = client.put(
            "/api/briefings/identities",
            headers=auth_headers,
            json={
                "tenant_id": test_tenant.id,
                "identities": [
                    {"provider": "github", "external_actor_id": "ada"},
                    {"provider": "jira", "external_actor_id": "jira-ada"},
                ],
            },
        )
        assert put.status_code == 200, put.text
        assert len(put.json()) == 2

        listed = client.get(
            f"/api/briefings/identities?tenant_id={test_tenant.id}",
            headers=auth_headers,
        )
        assert listed.status_code == 200
        providers = {row["provider"] for row in listed.json()}
        assert providers == {"github", "jira"}

    def test_manual_run_idempotent(
        self,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        test_project: Project,
        db_session: Session,
        test_user: User,
    ):
        create = client.post(
            "/api/briefings",
            headers=auth_headers,
            json=_create_payload(test_tenant.id, test_project.id, briefing_type="end_of_day"),
        )
        briefing_id = create.json()["id"]

        with patch("app.api.briefings.run_briefing_generation") as mock_run:
            run = BriefingRun(
                id=1,
                briefing_id=briefing_id,
                tenant_id=test_tenant.id,
                owner_user_id=test_user.id,
                status="completed",
                window_start=datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=12),
                window_end=datetime.now(UTC).replace(tzinfo=None),
                input_text="x",
                output_json='{"final_answer": {"answer": "done", "citations": []}}',
                started_at=datetime.now(UTC).replace(tzinfo=None),
                completed_at=datetime.now(UTC).replace(tzinfo=None),
            )
            mock_run.return_value = run
            first = client.post(f"/api/briefings/{briefing_id}/run", headers=auth_headers)
            second = client.post(f"/api/briefings/{briefing_id}/run", headers=auth_headers)
            assert first.status_code == 200
            assert second.status_code == 200
            assert mock_run.call_count == 2

        runs = client.get(f"/api/briefings/{briefing_id}/runs", headers=auth_headers)
        assert runs.status_code == 200

    def test_owner_isolation(
        self,
        client: TestClient,
        auth_headers: dict,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
        test_user: User,
    ):
        other_user = User(email="other-brief@example.com", hashed_password="x")
        other_user.tenants.append(test_tenant)
        db_session.add(other_user)
        db_session.commit()
        db_session.refresh(other_user)

        briefing = BriefingDefinition(
            owner_user_id=other_user.id,
            tenant_id=test_tenant.id,
            name="Not yours",
            briefing_type="morning_focus",
            schedule_time="09:00",
            timezone="UTC",
            enabled=True,
        )
        briefing.project_ids = [test_project.id]
        db_session.add(briefing)
        db_session.commit()
        db_session.refresh(briefing)

        resp = client.get(f"/api/briefings/{briefing.id}", headers=auth_headers)
        assert resp.status_code == 403
