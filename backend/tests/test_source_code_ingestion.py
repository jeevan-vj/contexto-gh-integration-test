import io
import os
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.ingestion.source_code import (
    SUPPORTED_EXTENSIONS,
    chunk_source_file,
    ingest_source_directory,
    _find_start_line,
)
from app.models.db import IngestionJob, Project, Tenant


# ---------------------------------------------------------------------------
# chunk_source_file
# ---------------------------------------------------------------------------

class TestChunkSourceFile:
    SAMPLE_PY = '''\
def hello():
    """Say hello."""
    print("hello world")


def goodbye():
    """Say goodbye."""
    print("goodbye world")
'''

    def test_returns_chunks_with_metadata(self):
        chunks = chunk_source_file(self.SAMPLE_PY, "src/hello.py", ".py")
        assert len(chunks) >= 1
        for chunk in chunks:
            assert "text" in chunk
            meta = chunk["metadata"]
            assert meta["file_path"] == "src/hello.py"
            assert meta["language"] == "py"
            assert meta["start_line"] is not None
            assert meta["end_line"] is not None

    def test_skips_empty_content(self):
        chunks = chunk_source_file("", "empty.py", ".py")
        assert chunks == []

    def test_unknown_extension_falls_back(self):
        chunks = chunk_source_file("some config = true\nother = false\n", "config.cfg", ".cfg")
        assert len(chunks) >= 1
        assert chunks[0]["metadata"]["language"] == "cfg"

    def test_line_numbers_are_positive(self):
        chunks = chunk_source_file(self.SAMPLE_PY, "mod.py", ".py")
        for chunk in chunks:
            assert chunk["metadata"]["start_line"] >= 1
            assert chunk["metadata"]["end_line"] >= chunk["metadata"]["start_line"]


# ---------------------------------------------------------------------------
# _find_start_line
# ---------------------------------------------------------------------------

class TestFindStartLine:
    def test_finds_exact_match(self):
        lines = ["line one", "line two", "line three"]
        assert _find_start_line(lines, "line two\nline three") == 2

    def test_returns_1_for_no_match(self):
        lines = ["aaa", "bbb"]
        assert _find_start_line(lines, "zzz") == 1


# ---------------------------------------------------------------------------
# ingest_source_directory
# ---------------------------------------------------------------------------

class TestIngestSourceDirectory:
    @patch("app.ingestion.source_code.upsert_chunks")
    def test_walks_and_ingests_supported_files(self, mock_upsert):
        mock_upsert.return_value = 3

        with tempfile.TemporaryDirectory() as tmpdir:
            (Path(tmpdir) / "main.py").write_text("def main(): pass")
            (Path(tmpdir) / "readme.md").write_text("# Hello")
            (Path(tmpdir) / "image.png").write_bytes(b"\x89PNG")

            total = ingest_source_directory(
                dir_path=Path(tmpdir),
                tenant_id=1,
                project_id=1,
                repo_name="test-repo",
            )

        assert total == 6  # 3 chunks each for 2 supported files
        assert mock_upsert.call_count == 2

    @patch("app.ingestion.source_code.upsert_chunks")
    def test_skips_excluded_dirs(self, mock_upsert):
        mock_upsert.return_value = 1

        with tempfile.TemporaryDirectory() as tmpdir:
            node_dir = Path(tmpdir) / "node_modules"
            node_dir.mkdir()
            (node_dir / "dep.js").write_text("var x = 1;")
            (Path(tmpdir) / "app.js").write_text("var y = 2;")

            total = ingest_source_directory(
                dir_path=Path(tmpdir),
                tenant_id=1,
                project_id=1,
                repo_name="test-repo",
            )

        assert mock_upsert.call_count == 1

    @patch("app.ingestion.source_code.upsert_chunks")
    def test_source_type_is_source_code(self, mock_upsert):
        mock_upsert.return_value = 1

        with tempfile.TemporaryDirectory() as tmpdir:
            (Path(tmpdir) / "lib.py").write_text("x = 1")
            ingest_source_directory(
                dir_path=Path(tmpdir),
                tenant_id=5,
                project_id=10,
                repo_name="my-repo",
            )

        call_kwargs = mock_upsert.call_args[1]
        assert call_kwargs["source_type"] == "source_code"
        assert call_kwargs["tenant_id"] == 5
        assert call_kwargs["project_id"] == 10


# ---------------------------------------------------------------------------
# API endpoint: POST /api/ingest/source-code
# ---------------------------------------------------------------------------

class TestIngestSourceCodeEndpoint:
    def _make_zip(self, files: dict[str, str]) -> io.BytesIO:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, content in files.items():
                zf.writestr(name, content)
        buf.seek(0)
        return buf

    @patch("app.api.ingest.ingest_source_directory")
    def test_ingest_source_code_success(
        self, mock_ingest, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project,
    ):
        mock_ingest.return_value = 8

        zip_buf = self._make_zip({"main.py": "print('hi')", "utils.py": "x = 1"})
        response = client.post(
            "/api/ingest/source-code",
            data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id), "repo_name": "test-repo"},
            files={"file": ("repo.zip", zip_buf, "application/zip")},
            headers=auth_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert data["source_type"] == "source_code"
        assert data["source_name"] == "test-repo"

    def test_ingest_source_code_rejects_non_zip(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project,
    ):
        response = client.post(
            "/api/ingest/source-code",
            data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("code.tar.gz", io.BytesIO(b"not a zip"), "application/gzip")},
            headers=auth_headers,
        )
        assert response.status_code == 400
        assert "zip" in response.json()["detail"].lower()

    def test_ingest_source_code_unauthorized_tenant(
        self, client: TestClient, auth_headers: dict, other_tenant: Tenant, test_project: Project,
    ):
        zip_buf = self._make_zip({"a.py": "pass"})
        response = client.post(
            "/api/ingest/source-code",
            data={"tenant_id": str(other_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("repo.zip", zip_buf, "application/zip")},
            headers=auth_headers,
        )
        assert response.status_code == 403

    def test_ingest_source_code_no_auth(
        self, client: TestClient, test_tenant: Tenant, test_project: Project,
    ):
        zip_buf = self._make_zip({"a.py": "pass"})
        response = client.post(
            "/api/ingest/source-code",
            data={"tenant_id": str(test_tenant.id), "project_id": str(test_project.id)},
            files={"file": ("repo.zip", zip_buf, "application/zip")},
        )
        assert response.status_code == 401
