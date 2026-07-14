"""TDD: ingestion status endpoint must enforce auth and tenant isolation."""

from sqlalchemy.orm import Session

from fastapi.testclient import TestClient

from app.models.db import IngestionJob


class TestIngestionStatusAuth:
    def test_status_requires_auth(self, client: TestClient, db_session: Session, test_tenant, test_project):
        job = IngestionJob(
            tenant_id=test_tenant.id,
            project_id=test_project.id,
            source_type="document",
            source_name="secret.pdf",
            status="completed",
        )
        db_session.add(job)
        db_session.commit()
        db_session.refresh(job)

        response = client.get(f"/api/ingest/status/{job.id}")
        assert response.status_code == 401

    def test_status_forbidden_other_tenant(
        self, client: TestClient, auth_headers: dict, db_session: Session, other_tenant, test_project
    ):
        job = IngestionJob(
            tenant_id=other_tenant.id,
            project_id=test_project.id,
            source_type="document",
            source_name="other-tenant.pdf",
            status="completed",
        )
        db_session.add(job)
        db_session.commit()
        db_session.refresh(job)

        response = client.get(f"/api/ingest/status/{job.id}", headers=auth_headers)
        assert response.status_code == 403

    def test_status_success_own_tenant(
        self, client: TestClient, auth_headers: dict, db_session: Session, test_tenant, test_project
    ):
        job = IngestionJob(
            tenant_id=test_tenant.id,
            project_id=test_project.id,
            source_type="document",
            source_name="mine.pdf",
            status="completed",
        )
        db_session.add(job)
        db_session.commit()
        db_session.refresh(job)

        response = client.get(f"/api/ingest/status/{job.id}", headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["source_name"] == "mine.pdf"
