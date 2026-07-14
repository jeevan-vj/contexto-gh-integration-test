"""TDD: re-index API (E3)."""

from unittest.mock import MagicMock, patch

from app.models.db import ReindexJob


class TestReindexApi:
    @patch("app.background.tasks.reindex.process_reindex_job")
    @patch("app.api.ingest.get_settings")
    def test_trigger_reindex(
        self, mock_settings, mock_task, client, auth_headers, test_tenant, test_project, db_session
    ):
        mock_settings.return_value.use_celery = True
        mock_task.delay.return_value = MagicMock(id="celery-1")

        response = client.post(
            f"/api/ingest/reindex?tenant_id={test_tenant.id}&project_id={test_project.id}",
            headers=auth_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] in ("queued", "running", "completed")
        assert "job_id" in data
        mock_task.delay.assert_called_once()

    def test_reindex_requires_auth(self, client, test_tenant):
        response = client.post(f"/api/ingest/reindex?tenant_id={test_tenant.id}")
        assert response.status_code == 401

    def test_reindex_status(self, client, auth_headers, test_tenant, test_project, db_session):
        job = ReindexJob(
            tenant_id=test_tenant.id,
            project_id=test_project.id,
            status="running",
            sources_total=5,
            sources_done=2,
        )
        db_session.add(job)
        db_session.commit()
        db_session.refresh(job)

        response = client.get(f"/api/ingest/reindex/{job.id}", headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["sources_total"] == 5
