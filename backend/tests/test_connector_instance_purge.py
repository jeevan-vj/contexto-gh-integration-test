"""Deleting a connector instance removes the evidence it indexed (GitHub E2E gap, 2026-12-15)."""

import json
import subprocess
import uuid
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from qdrant_client.http import models as qm
from sqlalchemy.orm import Session

from app.config import Settings
from app.connectors.crypto import encrypt_auth_data
from app.connectors.syncers.azure_devops import AzureDevOpsSyncer
from app.connectors.syncers.github import GitHubSyncer
from app.ingestion.source_code import ingest_source_directory
from app.models.db import ConnectorInstance, Project, Tenant
from app.vectordb.delete import delete_chunks_by_connector_instance

COLLECTION = "instance_purge"


@pytest.fixture
def qdrant():
    client = QdrantClient(":memory:")
    client.create_collection(
        collection_name=COLLECTION,
        vectors_config=qm.VectorParams(size=2, distance=qm.Distance.COSINE),
    )
    settings = Settings(qdrant_collection=COLLECTION)
    with (
        patch("app.vectordb.delete.get_settings", return_value=settings),
        patch("app.vectordb.delete.get_qdrant_client", return_value=client),
    ):
        yield client


def add_point(client: QdrantClient, *, tenant_id: int, project_id: int, instance_id: int | None, name: str) -> None:
    metadata = {} if instance_id is None else {"connector_instance_id": instance_id, "repo": "acme/api"}
    client.upsert(
        collection_name=COLLECTION,
        points=[
            qm.PointStruct(
                id=str(uuid.uuid4()),
                vector=[0.1, 0.2],
                payload={
                    "tenant_id": str(tenant_id),
                    "project_id": str(project_id),
                    "source_name": name,
                    "metadata": metadata,
                },
            )
        ],
    )


def names(client: QdrantClient) -> set[str]:
    records, _ = client.scroll(collection_name=COLLECTION, limit=100, with_payload=True)
    return {r.payload["source_name"] for r in records}


class TestDeleteChunksByConnectorInstance:
    def test_deletes_only_points_of_that_instance_in_its_scope(self, qdrant):
        add_point(qdrant, tenant_id=1, project_id=1, instance_id=7, name="mine")
        add_point(qdrant, tenant_id=1, project_id=1, instance_id=8, name="other-instance")
        add_point(qdrant, tenant_id=1, project_id=1, instance_id=None, name="upload")
        add_point(qdrant, tenant_id=1, project_id=2, instance_id=7, name="other-project")
        add_point(qdrant, tenant_id=2, project_id=1, instance_id=7, name="other-tenant")

        delete_chunks_by_connector_instance(tenant_id=1, project_id=1, connector_instance_id=7)

        assert names(qdrant) == {"other-instance", "upload", "other-project", "other-tenant"}

    def test_tenant_wide_instance_deletes_across_projects_of_its_tenant_only(self, qdrant):
        add_point(qdrant, tenant_id=1, project_id=1, instance_id=7, name="p1")
        add_point(qdrant, tenant_id=1, project_id=2, instance_id=7, name="p2")
        add_point(qdrant, tenant_id=2, project_id=1, instance_id=7, name="other-tenant")

        delete_chunks_by_connector_instance(tenant_id=1, project_id=None, connector_instance_id=7)

        assert names(qdrant) == {"other-tenant"}


def syncer_instance(config: dict) -> MagicMock:
    inst = MagicMock(spec=ConnectorInstance)
    inst.tenant_id = 1
    inst.project_id = 1
    inst.id = 42
    inst.config = config
    inst.auth_data_encrypted = "encrypted"
    return inst


class TestCodeChunksCarryConnectorInstance:
    def test_ingest_source_directory_merges_extra_metadata_into_chunks(self, tmp_path):
        (tmp_path / "README.md").write_text("# Kids chess\nLearn coordinates A1 to H8.\n")
        with patch("app.ingestion.source_code.upsert_chunks", return_value=1) as mock_upsert:
            ingest_source_directory(
                dir_path=tmp_path,
                tenant_id=1,
                project_id=1,
                repo_name="acme/api",
                repo_provider="github.com",
                extra_metadata={"connector_instance_id": 42},
            )

        chunk_meta = mock_upsert.call_args.kwargs["chunks"][0]["metadata"]
        assert chunk_meta["connector_instance_id"] == 42
        assert chunk_meta["file_path"] == "README.md"

    async def test_github_code_sync_tags_chunks_with_instance(self):
        cloned = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with (
            patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "synthetic"}),
            patch("app.connectors.syncers.github.subprocess.run", return_value=cloned),
            patch("app.connectors.syncers.github.ingest_source_directory", return_value=3) as mock_ingest,
        ):
            await GitHubSyncer(syncer_instance({"repos": ["acme/api"]}))._sync_code("acme/api")

        assert mock_ingest.call_args.kwargs["extra_metadata"]["connector_instance_id"] == 42

    async def test_azure_devops_repo_sync_tags_chunks_with_instance(self):
        cloned = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with (
            patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "synthetic"}),
            patch("app.connectors.syncers.azure_devops.subprocess.run", return_value=cloned),
            patch("app.connectors.syncers.azure_devops.delete_chunks_by_repo"),
            patch("app.connectors.syncers.azure_devops.ingest_source_directory", return_value=2) as mock_ingest,
        ):
            syncer = AzureDevOpsSyncer(syncer_instance({"organization": "contoso", "repos": ["payments"]}))
            await syncer._sync_repos("Platform")

        assert mock_ingest.call_args.kwargs["extra_metadata"]["connector_instance_id"] == 42


@pytest.fixture
def project_instance(db_session: Session, test_tenant: Tenant, test_project: Project) -> ConnectorInstance:
    inst = ConnectorInstance(
        tenant_id=test_tenant.id,
        project_id=test_project.id,
        connector_id="github",
        display_name="GitHub",
        status="active",
        auth_data_encrypted=encrypt_auth_data({"access_token": "synthetic"}),
        config_json=json.dumps({"repos": ["acme/api"]}),
    )
    db_session.add(inst)
    db_session.commit()
    db_session.refresh(inst)
    return inst


class TestDeleteInstanceEndpoint:
    def test_delete_purges_instance_evidence_in_its_scope(
        self, client: TestClient, auth_headers: dict, db_session: Session, project_instance: ConnectorInstance
    ):
        with patch("app.api.connectors.delete_chunks_by_connector_instance") as mock_purge:
            response = client.delete(f"/api/connectors/instances/{project_instance.id}", headers=auth_headers)

        assert response.status_code == 200
        mock_purge.assert_called_once_with(
            tenant_id=project_instance.tenant_id,
            project_id=project_instance.project_id,
            connector_instance_id=project_instance.id,
        )
        db_session.expire_all()
        assert db_session.get(ConnectorInstance, project_instance.id) is None

    def test_qdrant_failure_returns_503_and_keeps_instance(
        self, client: TestClient, auth_headers: dict, db_session: Session, project_instance: ConnectorInstance
    ):
        with patch(
            "app.api.connectors.delete_chunks_by_connector_instance", side_effect=ConnectionError("qdrant down")
        ):
            response = client.delete(f"/api/connectors/instances/{project_instance.id}", headers=auth_headers)

        assert response.status_code == 503
        db_session.expire_all()
        assert db_session.get(ConnectorInstance, project_instance.id) is not None

    def test_other_tenant_cannot_delete_or_purge(self, client: TestClient, auth_headers: dict, db_session: Session):
        other = Tenant(name="Other purge tenant")
        db_session.add(other)
        db_session.commit()
        foreign = ConnectorInstance(
            tenant_id=other.id,
            project_id=None,
            connector_id="github",
            display_name="Foreign",
            status="active",
            auth_data_encrypted=encrypt_auth_data({"access_token": "synthetic"}),
            config_json="{}",
        )
        db_session.add(foreign)
        db_session.commit()

        with patch("app.api.connectors.delete_chunks_by_connector_instance") as mock_purge:
            response = client.delete(f"/api/connectors/instances/{foreign.id}", headers=auth_headers)

        assert response.status_code == 403
        mock_purge.assert_not_called()
        db_session.expire_all()
        assert db_session.get(ConnectorInstance, foreign.id) is not None
