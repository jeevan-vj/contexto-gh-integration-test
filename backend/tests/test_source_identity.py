"""EKR-005: repository-qualified source identity for source-code points."""

import hashlib
import subprocess
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

from app.agents.synthesis import _build_citations_from_ids, _build_evidence_with_ids
from app.api.ingest import _derive_repo_name, _derive_repo_provider
from app.config import Settings
from app.connectors.syncers.azure_devops import AzureDevOpsSyncer
from app.connectors.syncers.github import GitHubSyncer
from app.indexing.fingerprint import INDEX_NAMESPACE, stable_chunk_point_id
from app.indexing.source_identity import (
    build_source_key,
    delete_legacy_source_code_points,
)
from app.ingestion.common import upsert_chunks
from app.ingestion.source_code import ingest_source_file
from app.models.db import ConnectorInstance
from app.vectordb.delete import delete_chunks_by_repo
from scripts.cleanup_legacy_source_code_points import main as cleanup_main

COLLECTION = "ekr005_identity"
SHARED_PATH = "src/payments/retry.py"
CODE_V1 = "def retry_payment(order_id):\n    return gateway.charge(order_id, attempts=3)\n"
CODE_V2 = "def retry_payment(order_id):\n    return gateway.charge(order_id, attempts=5, backoff=2)\n"
OTHER_CODE = "def retry_payment(order_id):\n    raise NotImplementedError('globex fork')\n"


class FakeEmbeddings:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    @staticmethod
    def _vector(text: str) -> list[float]:
        digest = hashlib.sha256(text.encode()).digest()
        return [(byte + 1) / 256 for byte in digest[:4]]


@pytest.fixture
def qdrant():
    client = QdrantClient(":memory:")
    client.create_collection(
        collection_name=COLLECTION,
        vectors_config=qm.VectorParams(size=4, distance=qm.Distance.COSINE),
    )
    settings = Settings(
        qdrant_collection=COLLECTION,
        rag_hybrid_search_enabled=False,
        rag_contextual_retrieval_enabled=False,
        rag_parent_child_chunks_enabled=False,
        rag_kg_enabled=False,
        rag_context_graph_enabled=False,
        indexing_use_legacy_delete_before=False,
    )
    with (
        patch("app.indexing.versioned_upsert.get_settings", return_value=settings),
        patch("app.indexing.versioned_upsert.get_qdrant_client", return_value=client),
        patch("app.indexing.versioned_upsert.get_embeddings", return_value=FakeEmbeddings()),
        patch("app.indexing.versioned_upsert.update_tenant_index_metadata"),
        patch("app.ingestion.common.get_settings", return_value=settings),
        patch("app.ingestion.common.get_embeddings", return_value=FakeEmbeddings()),
        patch("app.ingestion.common.get_qdrant_client", return_value=client),
        patch("app.ingestion.common._update_tenant_index_metadata"),
        patch("app.indexing.source_identity.get_settings", return_value=settings),
        patch("app.indexing.source_identity.get_qdrant_client", return_value=client),
        patch("app.vectordb.delete.get_settings", return_value=settings),
        patch("app.vectordb.delete.get_qdrant_client", return_value=client),
    ):
        yield client


def ingest(
    tmp_path: Path,
    *,
    repo: str,
    provider: str,
    content: str,
    relative: str = SHARED_PATH,
    tenant_id: int = 1,
    project_id: int = 1,
) -> int:
    file_path = tmp_path / f"t{tenant_id}p{project_id}" / repo.replace("/", "_") / provider / relative
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(content)
    return ingest_source_file(
        file_path=file_path,
        relative_path=relative,
        tenant_id=tenant_id,
        project_id=project_id,
        repo_name=repo,
        repo_provider=provider,
        source_url_prefix=f"https://{provider}/{repo}/blob/HEAD",
    )


def points(client: QdrantClient, **match: str) -> list[qm.Record]:
    conditions = [qm.FieldCondition(key=key, match=qm.MatchValue(value=value)) for key, value in match.items()]
    records, _ = client.scroll(
        collection_name=COLLECTION,
        scroll_filter=qm.Filter(must=conditions) if conditions else None,
        limit=1000,
        with_payload=True,
    )
    return records


def ids(records: list[qm.Record]) -> set[str]:
    return {str(record.id) for record in records}


def legacy_point(
    *,
    repo: str,
    source_name: str = SHARED_PATH,
    tenant_id: int = 1,
    project_id: int = 1,
    text: str = "legacy chunk",
) -> qm.PointStruct:
    key = f"{tenant_id}:{project_id}:source_code:{source_name}:0"
    return qm.PointStruct(
        id=str(uuid.uuid5(uuid.UUID(int=0), f"{repo}:{key}")),
        vector=FakeEmbeddings._vector(text),
        payload={
            "tenant_id": str(tenant_id),
            "project_id": str(project_id),
            "source_type": "source_code",
            "source_name": source_name,
            "repo": repo,
            "file_path": source_name,
            "source_revision": "legacy-rev",
            "chunk_text": text,
        },
    )


class TestNoCollision:
    def test_two_repos_same_path_keep_separate_points(self, qdrant, tmp_path):
        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1)
        ingest(tmp_path, repo="globex/payments", provider="github.com", content=OTHER_CODE)

        acme = points(qdrant, repo="acme/payments")
        globex = points(qdrant, repo="globex/payments")
        assert acme and globex
        assert ids(acme).isdisjoint(ids(globex))
        assert all(p.payload["chunk_text"].strip() in CODE_V1 for p in acme)
        assert all("globex fork" in p.payload["chunk_text"] for p in globex)

    def test_same_repo_name_on_two_providers_keeps_separate_points(self, qdrant, tmp_path):
        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1)
        ingest(tmp_path, repo="acme/payments", provider="gitlab.com", content=OTHER_CODE)

        github = points(qdrant, repo_provider="github.com")
        gitlab = points(qdrant, repo_provider="gitlab.com")
        assert github and gitlab
        assert ids(github).isdisjoint(ids(gitlab))

    def test_source_key_includes_provider_repo_and_path(self):
        key = build_source_key(
            source_type="source_code",
            source_name=SHARED_PATH,
            repo="acme/payments",
            repo_provider="github.com",
        )
        assert key == f"github.com|acme/payments|{SHARED_PATH}"
        other = build_source_key(
            source_type="source_code",
            source_name=SHARED_PATH,
            repo="globex/payments",
            repo_provider="github.com",
        )
        assert key != other

    def test_missing_provider_defaults_to_unknown(self):
        key = build_source_key(source_type="source_code", source_name="a.py", repo="acme/x")
        assert key == "unknown|acme/x|a.py"


class TestIsolatedUpdate:
    def test_reingesting_one_repo_leaves_the_other_untouched(self, qdrant, tmp_path):
        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1)
        ingest(tmp_path, repo="globex/payments", provider="github.com", content=OTHER_CODE)
        globex_before = {str(p.id): p.payload for p in points(qdrant, repo="globex/payments")}

        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V2)

        globex_after = {str(p.id): p.payload for p in points(qdrant, repo="globex/payments")}
        assert globex_after == globex_before
        acme = points(qdrant, repo="acme/payments")
        assert acme
        assert all("backoff=2" in p.payload["chunk_text"] for p in acme)
        assert len({p.payload["source_revision"] for p in acme}) == 1

    def test_legacy_delete_before_path_is_repo_scoped(self, qdrant, tmp_path):
        ingest(tmp_path, repo="globex/payments", provider="github.com", content=OTHER_CODE)
        globex_before = ids(points(qdrant, repo="globex/payments"))

        upsert_chunks_legacy = Settings(
            qdrant_collection=COLLECTION,
            rag_hybrid_search_enabled=False,
            rag_contextual_retrieval_enabled=False,
            rag_parent_child_chunks_enabled=False,
            indexing_use_legacy_delete_before=True,
        )
        with patch("app.ingestion.common.get_settings", return_value=upsert_chunks_legacy):
            upsert_chunks(
                tenant_id=1,
                project_id=1,
                source_type="source_code",
                source_name=SHARED_PATH,
                source_url="",
                chunks=[{"text": CODE_V2, "metadata": {"file_path": SHARED_PATH}}],
                repo="acme/payments",
                repo_provider="github.com",
            )
            upsert_chunks(
                tenant_id=1,
                project_id=1,
                source_type="source_code",
                source_name=SHARED_PATH,
                source_url="",
                chunks=[{"text": CODE_V2, "metadata": {"file_path": SHARED_PATH}}],
                repo="acme/payments",
                repo_provider="github.com",
            )

        assert ids(points(qdrant, repo="globex/payments")) == globex_before
        acme = points(qdrant, repo="acme/payments")
        assert len(acme) == 1
        assert acme[0].payload["source_key"] == f"github.com|acme/payments|{SHARED_PATH}"


OTHER_SCOPES = [(1, 2), (2, 1)]


def snapshot_scopes(client: QdrantClient) -> dict[tuple[str, str], dict[str, dict]]:
    snapshot: dict[tuple[str, str], dict[str, dict]] = {}
    for tenant_id, project_id in OTHER_SCOPES:
        records = points(client, tenant_id=str(tenant_id), project_id=str(project_id))
        snapshot[(str(tenant_id), str(project_id))] = {str(p.id): p.payload for p in records}
    return snapshot


class TestScopeIsolation:
    def seed_scopes(self, qdrant, tmp_path) -> dict:
        for tenant_id, project_id in [(1, 1), *OTHER_SCOPES]:
            ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1, tenant_id=tenant_id, project_id=project_id)
            qdrant.upsert(
                collection_name=COLLECTION,
                points=[legacy_point(repo="acme/payments", source_name="src/legacy.py", tenant_id=tenant_id, project_id=project_id)],
            )
        before = snapshot_scopes(qdrant)
        assert all(len(scope) == 2 for scope in before.values())
        return before

    def test_versioned_reingest_stays_in_tenant_and_project(self, qdrant, tmp_path):
        before = self.seed_scopes(qdrant, tmp_path)

        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V2)
        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V2, relative="src/legacy.py")

        assert snapshot_scopes(qdrant) == before
        home = points(qdrant, tenant_id="1", project_id="1")
        assert all("source_key" in p.payload for p in home)

    def test_legacy_delete_before_reingest_stays_in_tenant_and_project(self, qdrant, tmp_path):
        before = self.seed_scopes(qdrant, tmp_path)
        legacy_settings = Settings(
            qdrant_collection=COLLECTION,
            rag_hybrid_search_enabled=False,
            rag_contextual_retrieval_enabled=False,
            rag_parent_child_chunks_enabled=False,
            indexing_use_legacy_delete_before=True,
        )
        with patch("app.ingestion.common.get_settings", return_value=legacy_settings):
            for relative in (SHARED_PATH, "src/legacy.py"):
                upsert_chunks(
                    tenant_id=1,
                    project_id=1,
                    source_type="source_code",
                    source_name=relative,
                    source_url="",
                    chunks=[{"text": CODE_V2, "metadata": {"file_path": relative}}],
                    repo="acme/payments",
                    repo_provider="github.com",
                )

        assert snapshot_scopes(qdrant) == before
        home = points(qdrant, tenant_id="1", project_id="1")
        assert len(home) == 2
        assert all("source_key" in p.payload for p in home)


class TestRepoDeleteProvider:
    def test_repo_delete_spares_same_name_on_other_provider(self, qdrant, tmp_path):
        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1)
        ingest(tmp_path, repo="acme/payments", provider="gitlab.com", content=OTHER_CODE)
        legacy = legacy_point(repo="acme/payments", source_name="src/old.py")
        qdrant.upsert(collection_name=COLLECTION, points=[legacy])
        gitlab_before = ids(points(qdrant, repo_provider="gitlab.com"))

        delete_chunks_by_repo(tenant_id=1, project_id=1, repo="acme/payments", repo_provider="github.com")

        assert not points(qdrant, repo_provider="github.com")
        assert str(legacy.id) not in ids(points(qdrant))
        assert ids(points(qdrant, repo_provider="gitlab.com")) == gitlab_before

    def test_repo_delete_without_provider_keeps_previous_behaviour(self, qdrant, tmp_path):
        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1)
        ingest(tmp_path, repo="acme/payments", provider="gitlab.com", content=OTHER_CODE)
        ingest(tmp_path, repo="globex/payments", provider="github.com", content=OTHER_CODE)

        delete_chunks_by_repo(tenant_id=1, project_id=1, repo="acme/payments")

        assert not points(qdrant, repo="acme/payments")
        assert points(qdrant, repo="globex/payments")

    def test_repo_delete_stays_in_tenant_and_project(self, qdrant, tmp_path):
        for tenant_id, project_id in [(1, 1), *OTHER_SCOPES]:
            ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1, tenant_id=tenant_id, project_id=project_id)
        before = snapshot_scopes(qdrant)

        delete_chunks_by_repo(tenant_id=1, project_id=1, repo="acme/payments", repo_provider="github.com")

        assert not points(qdrant, tenant_id="1", project_id="1")
        assert snapshot_scopes(qdrant) == before


class TestDeterministicIds:
    def test_reingesting_identical_content_keeps_point_ids(self, qdrant, tmp_path):
        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1)
        first = ids(points(qdrant, repo="acme/payments"))
        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1)
        second = points(qdrant, repo="acme/payments")

        assert ids(second) == first
        assert len({p.payload["source_revision"] for p in second}) == 1

    def test_point_id_uses_source_key(self):
        source_key = f"github.com|acme/payments|{SHARED_PATH}"
        point_id = stable_chunk_point_id(
            tenant_id=1,
            project_id=1,
            source_type="source_code",
            source_name=SHARED_PATH,
            source_key=source_key,
            chunk_index=0,
        )
        expected = str(uuid.uuid5(INDEX_NAMESPACE, f"1:1:source_code:{source_key}:0"))
        assert point_id == expected

    def test_non_code_point_ids_match_previous_formula(self, qdrant):
        upsert_chunks(
            tenant_id=1,
            project_id=1,
            source_type="jira_issue",
            source_name="jira/APX-101",
            source_url="",
            chunks=[{"text": "MQ consumer lag after cap", "metadata": {}}],
        )
        stored = points(qdrant, source_type="jira_issue")
        expected = str(uuid.uuid5(INDEX_NAMESPACE, "1:1:jira_issue:jira/APX-101:0"))
        assert ids(stored) == {expected}
        assert stored[0].payload["source_key"] == "jira/APX-101"
        assert build_source_key(source_type="jira_issue", source_name="jira/APX-101", repo="x") == "jira/APX-101"

    def test_source_code_without_repo_falls_back_to_source_name(self):
        assert build_source_key(source_type="source_code", source_name="a.py") == "a.py"


class TestCitationFields:
    def test_payload_keeps_readable_name_and_repo_metadata(self, qdrant, tmp_path):
        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1)
        payload = points(qdrant, repo="acme/payments")[0].payload

        assert payload["source_name"] == SHARED_PATH
        assert payload["file_path"] == SHARED_PATH
        assert payload["repo"] == "acme/payments"
        assert payload["repo_provider"] == "github.com"
        assert payload["source_key"] == f"github.com|acme/payments|{SHARED_PATH}"
        assert payload["source_url"] == f"https://github.com/acme/payments/blob/HEAD/{SHARED_PATH}"

    def test_evidence_and_citation_return_repo_and_file_path(self, qdrant, tmp_path):
        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1)
        record = points(qdrant, repo="acme/payments")[0]
        chunks = [{"id": str(record.id), "score": 0.9, "payload": record.payload}]

        evidence, lookup = _build_evidence_with_ids(chunks)
        citations = _build_citations_from_ids([evidence[0]["id"]], lookup, max_citations=5)

        assert evidence[0]["repo"] == "acme/payments"
        assert evidence[0]["file_path"] == SHARED_PATH
        assert citations[0]["repo"] == "acme/payments"
        assert citations[0]["file_path"] == SHARED_PATH

    def test_github_issue_evidence_reads_top_level_repo(self):
        chunks = [
            {
                "id": "gh-1",
                "score": 0.8,
                "payload": {
                    "source_type": "github_issue",
                    "source_name": "acme/payments#12",
                    "chunk_text": "Retry storm after deploy",
                    "repo": "acme/payments",
                    "metadata": {"issue_number": 12},
                },
            }
        ]
        evidence, _ = _build_evidence_with_ids(chunks)
        assert evidence[0]["repo"] == "acme/payments"


class TestRepoNaming:
    @pytest.mark.parametrize(
        ("url", "name"),
        [
            ("https://github.com/acme/payments.git", "acme/payments"),
            ("https://github.com/globex/payments", "globex/payments"),
            ("https://github.com/acme/payments/", "acme/payments"),
            ("https://gitlab.com/group/sub/project.git", "group/sub/project"),
            ("https://dev.azure.com/org/proj/_git/repo", "org/proj/repo"),
            ("https://dev.azure.com/org/My%20Project/_git/repo", "org/My Project/repo"),
        ],
    )
    def test_derive_repo_name_is_owner_qualified(self, url, name):
        assert _derive_repo_name(url) == name

    @pytest.mark.parametrize(
        ("url", "provider"),
        [
            ("https://github.com/acme/payments.git", "github.com"),
            ("https://GitLab.com/group/project", "gitlab.com"),
            ("https://user:token@git.example.com:8443/team/repo.git", "git.example.com"),
        ],
    )
    def test_derive_repo_provider_is_host(self, url, provider):
        assert _derive_repo_provider(url) == provider

    def test_git_endpoint_passes_qualified_repo_and_provider(self, client, auth_headers, test_tenant, test_project):
        with (
            patch("app.api.ingest.subprocess.run") as mock_run,
            patch("app.api.ingest.ingest_source_directory", return_value=4) as mock_ingest,
        ):
            mock_run.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
            response = client.post(
                "/api/ingest/source-code-git",
                json={
                    "tenant_id": test_tenant.id,
                    "project_id": test_project.id,
                    "repo_url": "https://github.com/acme/payments.git",
                },
                headers=auth_headers,
            )

        assert response.status_code == 200
        assert response.json()["source_name"] == "acme/payments"
        kwargs = mock_ingest.call_args.kwargs
        assert kwargs["repo_name"] == "acme/payments"
        assert kwargs["repo_provider"] == "github.com"
        assert kwargs["dir_path"].name == "repo"


def connector_instance(config: dict) -> MagicMock:
    inst = MagicMock(spec=ConnectorInstance)
    inst.tenant_id = 1
    inst.project_id = 1
    inst.id = 1
    inst.config = config
    inst.auth_data_encrypted = "encrypted"
    return inst


class TestConnectorProviders:
    async def test_github_code_sync_passes_github_provider(self):
        cloned = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with (
            patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "synthetic"}),
            patch("app.connectors.syncers.github.subprocess.run", return_value=cloned),
            patch("app.connectors.syncers.github.ingest_source_directory", return_value=3) as mock_ingest,
        ):
            await GitHubSyncer(connector_instance({"repos": ["acme/payments"]}))._sync_code("acme/payments")

        kwargs = mock_ingest.call_args.kwargs
        assert kwargs["repo_name"] == "acme/payments"
        assert kwargs["repo_provider"] == "github.com"

    async def test_azure_devops_repo_sync_passes_azure_provider(self):
        cloned = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with (
            patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "synthetic"}),
            patch("app.connectors.syncers.azure_devops.subprocess.run", return_value=cloned),
            patch("app.connectors.syncers.azure_devops.delete_chunks_by_repo") as mock_delete,
            patch("app.connectors.syncers.azure_devops.ingest_source_directory", return_value=2) as mock_ingest,
        ):
            syncer = AzureDevOpsSyncer(connector_instance({"organization": "contoso", "repos": ["payments"]}))
            await syncer._sync_repos("Platform")

        kwargs = mock_ingest.call_args.kwargs
        assert kwargs["repo_name"] == "contoso/Platform/payments"
        assert kwargs["repo_provider"] == "dev.azure.com"
        assert mock_delete.call_args.kwargs["repo"] == "contoso/Platform/payments"
        assert mock_delete.call_args.kwargs["repo_provider"] == "dev.azure.com"

    async def test_github_push_and_full_sync_delete_with_github_provider(self):
        inst = connector_instance({"repos": ["acme/payments"], "source_types": ["repository"]})
        with (
            patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "synthetic"}),
            patch("app.connectors.syncers.github.delete_chunks_by_repo") as mock_delete,
            patch.object(GitHubSyncer, "_sync_code", return_value=1),
        ):
            syncer = GitHubSyncer(inst)
            await syncer.sync_incremental("push", {"repository": {"full_name": "acme/payments"}})
            await syncer.sync()

        assert mock_delete.call_count >= 2
        for call in mock_delete.call_args_list:
            assert call.kwargs["repo"] == "acme/payments"
            assert call.kwargs["repo_provider"] == "github.com"


class TestLegacyCleanup:
    def test_reingest_removes_only_same_repo_legacy_points(self, qdrant, tmp_path):
        acme_legacy = legacy_point(repo="acme/payments")
        globex_legacy = legacy_point(repo="globex/payments")
        qdrant.upsert(collection_name=COLLECTION, points=[acme_legacy, globex_legacy])

        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1)

        remaining = ids(points(qdrant))
        assert str(acme_legacy.id) not in remaining
        assert str(globex_legacy.id) in remaining
        assert all("source_key" in p.payload for p in points(qdrant, repo="acme/payments"))

    def test_cleanup_is_idempotent_and_spares_keyed_and_other_points(self, qdrant, tmp_path):
        ingest(tmp_path, repo="acme/payments", provider="github.com", content=CODE_V1)
        upsert_chunks(
            tenant_id=1,
            project_id=1,
            source_type="jira_issue",
            source_name="jira/APX-101",
            source_url="",
            chunks=[{"text": "MQ consumer lag after cap", "metadata": {}}],
        )
        kept = ids(points(qdrant))
        legacy = [legacy_point(repo="globex/payments"), legacy_point(repo="acme/payments", source_name="src/old.py")]
        qdrant.upsert(collection_name=COLLECTION, points=legacy)

        assert delete_legacy_source_code_points(dry_run=True) == 2
        assert ids(points(qdrant)) == kept | ids(legacy)

        assert delete_legacy_source_code_points() == 2
        assert ids(points(qdrant)) == kept
        assert delete_legacy_source_code_points() == 0
        assert ids(points(qdrant)) == kept

    def test_cli_refuses_unscoped_delete_without_all_tenants(self, qdrant, capsys):
        legacy = legacy_point(repo="acme/payments")
        qdrant.upsert(collection_name=COLLECTION, points=[legacy])

        assert cleanup_main([]) == 2
        assert str(legacy.id) in ids(points(qdrant))
        assert "--all-tenants" in capsys.readouterr().err

        assert cleanup_main(["--dry-run"]) == 0
        assert cleanup_main(["--tenant-id", "1"]) == 0
        assert str(legacy.id) not in ids(points(qdrant))

    def test_cli_all_tenants_deletes_everywhere(self, qdrant):
        qdrant.upsert(collection_name=COLLECTION, points=[legacy_point(repo="acme/payments", tenant_id=1), legacy_point(repo="acme/payments", tenant_id=2)])

        assert cleanup_main(["--all-tenants"]) == 0
        assert delete_legacy_source_code_points(dry_run=True) == 0

    def test_cleanup_respects_tenant_and_project_scope(self, qdrant):
        in_scope = legacy_point(repo="acme/payments", project_id=1)
        out_of_scope = legacy_point(repo="acme/payments", project_id=2)
        qdrant.upsert(collection_name=COLLECTION, points=[in_scope, out_of_scope])

        assert delete_legacy_source_code_points(tenant_id=1, project_id=1) == 1
        remaining = ids(points(qdrant))
        assert str(in_scope.id) not in remaining
        assert str(out_of_scope.id) in remaining
