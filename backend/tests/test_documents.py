"""STAB-006: document path traversal containment under tenant/project upload root."""

from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.documents import get_document
from app.models.db import Project, Tenant
from app.storage.local import LocalStorage
from app.storage.path_safety import UnsafePathError


class TestLocalStoragePathContainment:
    def test_save_and_get_nested_relative_path(self, tmp_path: Path) -> None:
        storage = LocalStorage(base_dir=str(tmp_path))
        src = tmp_path / "upload.txt"
        src.write_text("ok", encoding="utf-8")

        url = storage.save(1, 2, "nested/docs/guide.pdf", src)
        assert url == "/api/documents/1/2/nested/docs/guide.pdf"

        resolved = storage.get_path(1, 2, "nested/docs/guide.pdf")
        assert resolved is not None
        assert resolved.read_text(encoding="utf-8") == "ok"
        assert resolved.is_relative_to((tmp_path / "1" / "2").resolve())

    def test_rejects_plain_parent_traversal_on_save(self, tmp_path: Path) -> None:
        storage = LocalStorage(base_dir=str(tmp_path))
        src = tmp_path / "upload.txt"
        src.write_text("x", encoding="utf-8")

        with pytest.raises(UnsafePathError):
            storage.save(1, 2, "../escape.txt", src)

        assert not (tmp_path / "escape.txt").exists()
        assert not (tmp_path / "1" / "escape.txt").exists()

    def test_rejects_absolute_path_on_save(self, tmp_path: Path) -> None:
        storage = LocalStorage(base_dir=str(tmp_path))
        src = tmp_path / "upload.txt"
        src.write_text("x", encoding="utf-8")
        outside = tmp_path / "outside.txt"

        with pytest.raises(UnsafePathError):
            storage.save(1, 2, str(outside.resolve()), src)

        assert not outside.exists()

    def test_get_path_rejects_parent_traversal(self, tmp_path: Path) -> None:
        storage = LocalStorage(base_dir=str(tmp_path))
        secret = tmp_path / "secret.txt"
        secret.write_text("leak", encoding="utf-8")

        with pytest.raises(UnsafePathError):
            storage.get_path(1, 2, "../secret.txt")


class TestDocumentServePathTraversal:
    def test_serves_safe_nested_document(
        self,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        test_project: Project,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path))
        from app.config import get_settings

        get_settings.cache_clear()

        storage = LocalStorage(base_dir=str(tmp_path))
        src = tmp_path / "payload.md"
        src.write_text("# hello", encoding="utf-8")
        storage.save(test_tenant.id, test_project.id, "nested/hello.md", src)

        response = client.get(
            f"/api/documents/{test_tenant.id}/{test_project.id}/nested/hello.md",
            headers=auth_headers,
        )
        assert response.status_code == 200
        assert b"# hello" in response.content
        get_settings.cache_clear()

    def test_handler_rejects_plain_dotdot_filename(
        self,
        test_tenant: Tenant,
        test_project: Project,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Exercise plain ``..`` at the handler (HTTP clients collapse ``/../`` in URLs)."""
        monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path))
        from app.config import get_settings

        get_settings.cache_clear()

        secret = tmp_path / "secret.txt"
        secret.write_text("should-not-leak", encoding="utf-8")

        with pytest.raises(HTTPException) as exc_info:
            get_document(
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                filename="../secret.txt",
                current_user={
                    "id": 1,
                    "tenant_ids": [test_tenant.id],
                    "tenant_roles": {str(test_tenant.id): "admin"},
                },
            )
        assert exc_info.value.status_code == 400
        assert "path" in exc_info.value.detail.lower()
        get_settings.cache_clear()

    def test_rejects_url_encoded_dotdot_traversal(
        self,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        test_project: Project,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path))
        from app.config import get_settings

        get_settings.cache_clear()

        secret = tmp_path / "secret.txt"
        secret.write_text("should-not-leak", encoding="utf-8")

        encoded = quote("../secret.txt", safe="")
        response = client.get(
            f"/api/documents/{test_tenant.id}/{test_project.id}/{encoded}",
            headers=auth_headers,
        )
        assert response.status_code == 400
        assert "path" in response.json()["detail"].lower()
        get_settings.cache_clear()

    def test_rejects_encoded_slash_parent_segments(
        self,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        test_project: Project,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path))
        from app.config import get_settings

        get_settings.cache_clear()

        secret = tmp_path / "secret.txt"
        secret.write_text("should-not-leak", encoding="utf-8")

        # %2e%2e%2fsecret.txt -> ../secret.txt after unquote
        response = client.get(
            f"/api/documents/{test_tenant.id}/{test_project.id}/%2e%2e%2fsecret.txt",
            headers=auth_headers,
        )
        assert response.status_code == 400
        get_settings.cache_clear()
