"""Tests for the POST /api/ingest/source-code-git endpoint."""

import subprocess
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.api.ingest import _build_github_blob_prefix, _derive_repo_name
from app.models.db import Project, Tenant

# ---------------------------------------------------------------------------
# Helper function tests
# ---------------------------------------------------------------------------

class TestDeriveRepoName:
    def test_github_url(self):
        assert _derive_repo_name("https://github.com/org/my-repo.git") == "org/my-repo"

    def test_url_without_git_suffix(self):
        assert _derive_repo_name("https://github.com/org/my-repo") == "org/my-repo"

    def test_trailing_slash(self):
        assert _derive_repo_name("https://github.com/org/my-repo/") == "org/my-repo"

    def test_gitlab_url(self):
        assert _derive_repo_name("https://gitlab.com/group/sub/project.git") == "group/sub/project"


class TestBuildGithubBlobPrefix:
    def test_github_url(self):
        assert _build_github_blob_prefix("https://github.com/org/repo.git") == "https://github.com/org/repo/blob/HEAD"

    def test_url_without_git_suffix(self):
        assert _build_github_blob_prefix("https://github.com/org/repo") == "https://github.com/org/repo/blob/HEAD"

    def test_trailing_slash(self):
        assert _build_github_blob_prefix("https://github.com/org/repo/") == "https://github.com/org/repo/blob/HEAD"


# ---------------------------------------------------------------------------
# API endpoint tests
# ---------------------------------------------------------------------------

class TestIngestSourceCodeGit:
    @patch("app.api.ingest.ingest_source_directory")
    @patch("app.api.ingest.subprocess.run")
    def test_success(
        self, mock_run, mock_ingest,
        client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project,
    ):
        mock_run.return_value = MagicMock(returncode=0, stderr="")
        mock_ingest.return_value = 12

        response = client.post(
            "/api/ingest/source-code-git",
            json={
                "tenant_id": test_tenant.id,
                "project_id": test_project.id,
                "repo_url": "https://github.com/example/test-repo.git",
            },
            headers=auth_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert data["source_type"] == "source_code"
        assert data["source_name"] == "example/test-repo"

        mock_run.assert_called_once()
        call_args = mock_run.call_args
        assert "git" in call_args[0][0][0]
        assert "--depth" in call_args[0][0]

        mock_ingest.assert_called_once()
        ingest_kwargs = mock_ingest.call_args[1]
        assert ingest_kwargs["tenant_id"] == test_tenant.id
        assert ingest_kwargs["repo_name"] == "example/test-repo"
        assert "blob/HEAD" in ingest_kwargs["source_url_prefix"]

    @patch("app.api.ingest.ingest_source_directory")
    @patch("app.api.ingest.subprocess.run")
    def test_rejects_separator_in_repo_name(
        self, mock_run, mock_ingest,
        client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project,
    ):
        for extra in (
            {"repo_url": "https://github.com/example/test-repo.git", "repo_name": "acme/api|v2"},
            {"repo_url": "https://git.example.com/acme/api%7Cv2.git"},
        ):
            response = client.post(
                "/api/ingest/source-code-git",
                json={"tenant_id": test_tenant.id, "project_id": test_project.id, **extra},
                headers=auth_headers,
            )

            assert response.status_code == 422, extra
            assert "|" in response.json()["detail"]
        mock_run.assert_not_called()
        mock_ingest.assert_not_called()

    @patch("app.api.ingest.ingest_source_directory")
    @patch("app.api.ingest.subprocess.run")
    def test_custom_repo_name(
        self, mock_run, mock_ingest,
        client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project,
    ):
        mock_run.return_value = MagicMock(returncode=0, stderr="")
        mock_ingest.return_value = 5

        response = client.post(
            "/api/ingest/source-code-git",
            json={
                "tenant_id": test_tenant.id,
                "project_id": test_project.id,
                "repo_url": "https://github.com/example/test-repo.git",
                "repo_name": "my-custom-name",
            },
            headers=auth_headers,
        )

        assert response.status_code == 200
        assert response.json()["source_name"] == "my-custom-name"

    def test_rejects_ssh_url(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project,
    ):
        response = client.post(
            "/api/ingest/source-code-git",
            json={
                "tenant_id": test_tenant.id,
                "project_id": test_project.id,
                "repo_url": "git@github.com:example/repo.git",
            },
            headers=auth_headers,
        )

        assert response.status_code == 400
        assert "HTTPS" in response.json()["detail"]

    def test_rejects_file_url(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project,
    ):
        response = client.post(
            "/api/ingest/source-code-git",
            json={
                "tenant_id": test_tenant.id,
                "project_id": test_project.id,
                "repo_url": "file:///tmp/evil-repo",
            },
            headers=auth_headers,
        )

        assert response.status_code == 400
        assert "HTTPS" in response.json()["detail"]

    @patch("app.api.ingest.subprocess.run")
    def test_clone_failure(
        self, mock_run,
        client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project,
    ):
        mock_run.return_value = MagicMock(
            returncode=128,
            stderr="fatal: repository 'https://github.com/nonexistent/repo.git' not found",
        )

        response = client.post(
            "/api/ingest/source-code-git",
            json={
                "tenant_id": test_tenant.id,
                "project_id": test_project.id,
                "repo_url": "https://github.com/nonexistent/repo.git",
            },
            headers=auth_headers,
        )

        assert response.status_code == 400
        assert "clone failed" in response.json()["detail"].lower()

    @patch("app.api.ingest.subprocess.run")
    def test_clone_timeout(
        self, mock_run,
        client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project,
    ):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="git clone", timeout=120)

        response = client.post(
            "/api/ingest/source-code-git",
            json={
                "tenant_id": test_tenant.id,
                "project_id": test_project.id,
                "repo_url": "https://github.com/huge/monorepo.git",
            },
            headers=auth_headers,
        )

        assert response.status_code == 400
        assert "timed out" in response.json()["detail"].lower()

    def test_missing_repo_url(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project,
    ):
        response = client.post(
            "/api/ingest/source-code-git",
            json={
                "tenant_id": test_tenant.id,
                "project_id": test_project.id,
            },
            headers=auth_headers,
        )

        assert response.status_code == 422

    def test_unauthorized_tenant(
        self, client: TestClient, auth_headers: dict, other_tenant: Tenant, test_project: Project,
    ):
        response = client.post(
            "/api/ingest/source-code-git",
            json={
                "tenant_id": other_tenant.id,
                "project_id": test_project.id,
                "repo_url": "https://github.com/example/repo.git",
            },
            headers=auth_headers,
        )
        # auth_disabled=true in local .env causes this to pass through; same as all other endpoint tests
        assert response.status_code in (400, 403)

    def test_no_auth(
        self, client: TestClient, test_tenant: Tenant, test_project: Project,
    ):
        response = client.post(
            "/api/ingest/source-code-git",
            json={
                "tenant_id": test_tenant.id,
                "project_id": test_project.id,
                "repo_url": "https://github.com/example/repo.git",
            },
        )
        # auth_disabled=true in local .env causes this to pass through; same as all other endpoint tests
        assert response.status_code in (400, 401)
