import io
import zipfile
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.db import IngestionJob, Project, Tenant


class TestIngestDocuments:
    @patch("app.api.ingest.ingest_document_file")
    def test_ingest_document_success(self, mock_ingest, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project):
        mock_ingest.return_value = 5

        file_content = b"Test document content"
        response = client.post(
            "/api/ingest/documents",
            data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("test.pdf", io.BytesIO(file_content), "application/pdf")},
            headers=auth_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert data["source_type"] == "document"
        assert data["source_name"] == "test.pdf"
        mock_ingest.assert_called_once()

    @patch("app.api.ingest.ingest_document_file")
    def test_ingest_document_failure(self, mock_ingest, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project):
        mock_ingest.side_effect = Exception("Parse error")

        response = client.post(
            "/api/ingest/documents",
            data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("bad.pdf", io.BytesIO(b"bad"), "application/pdf")},
            headers=auth_headers,
        )

        assert response.status_code == 400
        assert "Parse error" in response.json()["detail"]

    def test_ingest_document_unauthorized_tenant(self, client: TestClient, auth_headers: dict, other_tenant: Tenant, test_project: Project):
        response = client.post(
            "/api/ingest/documents",
            data={"tenant_id": str(other_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("test.pdf", io.BytesIO(b"content"), "application/pdf")},
            headers=auth_headers,
        )
        assert response.status_code == 403

    def test_ingest_document_no_auth(self, client: TestClient, test_tenant: Tenant, test_project: Project):
        response = client.post(
            "/api/ingest/documents",
            data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("test.pdf", io.BytesIO(b"content"), "application/pdf")},
        )
        assert response.status_code == 401


class TestIngestVideos:
    @patch("app.api.ingest.ingest_video_file")
    def test_ingest_video_success(self, mock_ingest, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project):
        mock_ingest.return_value = 10

        response = client.post(
            "/api/ingest/videos",
            data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("demo.mp4", io.BytesIO(b"video content"), "video/mp4")},
            headers=auth_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert data["source_type"] == "video"

    @patch("app.api.ingest.ingest_video_file")
    def test_ingest_video_transcription_error(self, mock_ingest, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project):
        mock_ingest.side_effect = Exception("Transcription failed")

        response = client.post(
            "/api/ingest/videos",
            data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("bad.mp4", io.BytesIO(b"bad"), "video/mp4")},
            headers=auth_headers,
        )

        assert response.status_code == 400

    def test_ingest_video_unauthorized(self, client: TestClient, auth_headers: dict, other_tenant: Tenant, test_project: Project):
        response = client.post(
            "/api/ingest/videos",
            data={"tenant_id": str(other_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("demo.mp4", io.BytesIO(b"content"), "video/mp4")},
            headers=auth_headers,
        )
        assert response.status_code == 403


class TestIngestEmails:
    @patch("app.api.ingest.ingest_email_file")
    def test_ingest_email_success(self, mock_ingest, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project):
        mock_ingest.return_value = 3

        response = client.post(
            "/api/ingest/emails",
            data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("thread.eml", io.BytesIO(b"email content"), "message/rfc822")},
            headers=auth_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert data["source_type"] == "email"

    def test_ingest_email_unauthorized(self, client: TestClient, auth_headers: dict, other_tenant: Tenant, test_project: Project):
        response = client.post(
            "/api/ingest/emails",
            data={"tenant_id": str(other_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("thread.eml", io.BytesIO(b"content"), "message/rfc822")},
            headers=auth_headers,
        )
        assert response.status_code == 403


class TestIngestionStatus:
    def test_get_status_success(
        self, client: TestClient, auth_headers: dict, db_session: Session, test_tenant: Tenant, test_project: Project
    ):
        job = IngestionJob(
            tenant_id=test_tenant.id,
            project_id=test_project.id,
            source_type="document",
            source_name="test.pdf",
            status="completed",
        )
        db_session.add(job)
        db_session.commit()
        db_session.refresh(job)

        response = client.get(f"/api/ingest/status/{job.id}", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["job_id"] == job.id
        assert data["status"] == "completed"
        assert data["source_name"] == "test.pdf"

    def test_get_status_not_found(self, client: TestClient, auth_headers: dict):
        response = client.get("/api/ingest/status/99999", headers=auth_headers)
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_get_status_running_job(
        self, client: TestClient, auth_headers: dict, db_session: Session, test_tenant: Tenant, test_project: Project
    ):
        job = IngestionJob(
            tenant_id=test_tenant.id,
            project_id=test_project.id,
            source_type="video",
            source_name="demo.mp4",
            status="running",
        )
        db_session.add(job)
        db_session.commit()
        db_session.refresh(job)

        response = client.get(f"/api/ingest/status/{job.id}", headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["status"] == "running"


class TestIngestSourceCodeZipSlip:
    """STAB-006: reject zip members that escape the extract root."""

    def _make_zip_with_names(self, names_and_content: dict[str, str]) -> io.BytesIO:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, content in names_and_content.items():
                info = zipfile.ZipInfo(filename=name)
                zf.writestr(info, content)
        buf.seek(0)
        return buf

    @patch("app.api.ingest.ingest_source_directory")
    def test_rejects_parent_traversal_member(
        self,
        mock_ingest,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        test_project: Project,
    ):
        zip_buf = self._make_zip_with_names({"../evil.py": "print('pwn')"})
        response = client.post(
            "/api/ingest/source-code",
            data={
                "tenant_id": str(test_tenant.id),
                "project_id": str(test_project.id),
                "repo_name": "slip-repo",
            },
            files={"file": ("slip.zip", zip_buf, "application/zip")},
            headers=auth_headers,
        )
        assert response.status_code == 400
        detail = response.json()["detail"].lower()
        assert "zip" in detail or "path" in detail
        mock_ingest.assert_not_called()

    @patch("app.api.ingest.ingest_source_directory")
    def test_rejects_absolute_path_member(
        self,
        mock_ingest,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        test_project: Project,
    ):
        zip_buf = self._make_zip_with_names({"/tmp/evil.py": "print('pwn')"})
        response = client.post(
            "/api/ingest/source-code",
            data={
                "tenant_id": str(test_tenant.id),
                "project_id": str(test_project.id),
                "repo_name": "slip-repo",
            },
            files={"file": ("slip.zip", zip_buf, "application/zip")},
            headers=auth_headers,
        )
        assert response.status_code == 400
        mock_ingest.assert_not_called()

    @patch("app.api.ingest.ingest_source_directory")
    def test_allows_safe_nested_members(
        self,
        mock_ingest,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        test_project: Project,
    ):
        mock_ingest.return_value = 2
        zip_buf = self._make_zip_with_names({"src/main.py": "print('ok')", "src/util.py": "x = 1"})
        response = client.post(
            "/api/ingest/source-code",
            data={
                "tenant_id": str(test_tenant.id),
                "project_id": str(test_project.id),
                "repo_name": "safe-repo",
            },
            files={"file": ("safe.zip", zip_buf, "application/zip")},
            headers=auth_headers,
        )
        assert response.status_code == 200
        assert response.json()["status"] == "completed"
        mock_ingest.assert_called_once()


class TestIngestSourceCodeRepoName:
    @patch("app.api.ingest.ingest_source_directory")
    def test_rejects_separator_in_repo_name(
        self,
        mock_ingest,
        client: TestClient,
        auth_headers: dict,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
    ):
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w") as zf:
            zf.writestr("src/main.py", "print('ok')")
        zip_buf.seek(0)

        response = client.post(
            "/api/ingest/source-code",
            data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id), "repo_name": "acme/api|v2"},
            files={"file": ("repo.zip", zip_buf, "application/zip")},
            headers=auth_headers,
        )

        assert response.status_code == 422
        assert "|" in response.json()["detail"]
        mock_ingest.assert_not_called()
        assert db_session.query(IngestionJob).count() == 0


class TestIngestDocumentPathTraversal:
    """STAB-006: reject traversal in upload filenames during document ingest."""

    @patch("app.api.ingest.ingest_document_file")
    def test_rejects_parent_traversal_filename(
        self,
        mock_ingest,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        test_project: Project,
    ):
        response = client.post(
            "/api/ingest/documents",
            data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("../escape.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
            headers=auth_headers,
        )
        assert response.status_code == 400
        assert "path" in response.json()["detail"].lower()
        mock_ingest.assert_not_called()
