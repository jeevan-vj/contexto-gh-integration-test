"""EKR-004: delta syncs must not delete evidence they did not re-list."""

from __future__ import annotations

import json
from collections.abc import Generator
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.connectors.crypto import encrypt_auth_data
from app.connectors.delta import record_item
from app.connectors.syncers.azure_devops import AzureDevOpsSyncer
from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.connectors.syncers.onenote import OneNoteSyncer
from app.models.db import ConnectorInstance, ConnectorSyncItem

T0 = datetime(2026, 11, 1, 9, 0, 0)
T1 = datetime(2026, 11, 2, 9, 0, 0)


class PlainSyncer(BaseSyncer):
    """Concrete syncer for exercising BaseSyncer ledger helpers directly."""

    async def sync(self) -> SyncResult:
        return SyncResult()

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        return SyncResult()


# Jira and Confluence run on the connector framework; tests/test_native_jira_connector.py and
# tests/test_native_confluence_connector.py cover EKR-004 there.


@pytest.fixture
def ledger(test_engine) -> Generator[MagicMock, None, None]:
    """Use the real ledger tables; mock embedding writes and Qdrant deletes."""
    testing_session = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    delete_chunks = MagicMock(return_value=0)
    with (
        patch("app.connectors.delta.SessionLocal", testing_session),
        patch("app.connectors.syncers.base.ingest_text_content", return_value=1),
        patch("app.connectors.syncers.base.delete_chunks_by_source", delete_chunks),
    ):
        yield delete_chunks


def _make_instance(db_session: Session, connector_id: str, config: dict[str, Any]) -> ConnectorInstance:
    inst = ConnectorInstance(
        tenant_id=1,
        project_id=1,
        connector_id=connector_id,
        display_name=connector_id,
        status="active",
        auth_data_encrypted=encrypt_auth_data({"access_token": "x"}),
        config_json=json.dumps({"base_url": "https://example.atlassian.net", **config}),
    )
    db_session.add(inst)
    db_session.commit()
    db_session.refresh(inst)
    return inst


def _ledger_names(db_session: Session, inst: ConnectorInstance) -> set[str]:
    db_session.expire_all()
    rows = db_session.scalars(
        select(ConnectorSyncItem).where(ConnectorSyncItem.connector_instance_id == inst.id)
    ).all()
    return {row.source_name for row in rows}


def _deleted_names(delete_chunks: MagicMock) -> set[str]:
    return {call.kwargs["source_name"] for call in delete_chunks.call_args_list}


class TestEmptyTextKeepsLedgerRow:
    async def test_empty_text_touches_existing_item(self, db_session, ledger):
        inst = _make_instance(db_session, "jira", {"projects": ["ALPHA"]})
        first_seen = datetime.utcnow() - timedelta(hours=1)
        record_item(
            connector_instance_id=inst.id,
            source_name="ALPHA/1",
            source_type="jira_issue",
            content_hash="old",
            seen_at=first_seen,
        )
        run_started_at = datetime.utcnow()
        syncer = PlainSyncer(inst)

        await syncer._ingest_if_changed(
            source_name="ALPHA/1",
            source_type="jira_issue",
            text="   ",
            seen_at=run_started_at,
        )
        removed = await syncer._reconcile_deletes(
            run_started_at=run_started_at,
            source_type="jira_issue",
            source_name_prefix="ALPHA/",
        )

        assert removed == 0
        assert _ledger_names(db_session, inst) == {"ALPHA/1"}


class TestReconcilePrefix:
    async def test_prefix_does_not_treat_underscore_as_wildcard(self, db_session, ledger):
        inst = _make_instance(db_session, "jira", {"projects": ["A_B"]})
        old = datetime.utcnow() - timedelta(hours=1)
        for name in ("A_B/1", "AXB/1"):
            record_item(
                connector_instance_id=inst.id,
                source_name=name,
                source_type="jira_issue",
                content_hash="h",
                seen_at=old,
            )
        syncer = PlainSyncer(inst)

        await syncer._reconcile_deletes(
            run_started_at=datetime.utcnow(),
            source_type="jira_issue",
            source_name_prefix="A_B/",
        )

        assert _deleted_names(ledger) == {"A_B/1"}


class TestAzureDevOpsPartialFailure:
    async def test_first_run_does_not_delete_failed_project_items(self, db_session, ledger):
        inst = _make_instance(
            db_session,
            "azure_devops",
            {"organization": "org", "projects": ["Good", "Bad"], "source_types": ["work_items"]},
        )
        old = datetime.utcnow() - timedelta(hours=1)
        for name in ("Good/work-items/1", "Good/work-items/2", "Bad/work-items/9"):
            record_item(
                connector_instance_id=inst.id,
                source_name=name,
                source_type="ado_work_item",
                content_hash="h",
                seen_at=old,
            )
        syncer = AzureDevOpsSyncer(inst)

        async def fake_work_items(**kwargs: Any) -> tuple[int, datetime | None]:
            if kwargs["project"] == "Bad":
                raise RuntimeError("Bad unavailable")
            await syncer._ingest_if_changed(
                source_name="Good/work-items/1",
                source_type="ado_work_item",
                text="item 1",
                seen_at=kwargs["seen_at"],
            )
            return 1, None

        syncer._sync_work_items = fake_work_items
        with patch.object(AzureDevOpsSyncer, "_base_url", return_value="https://dev.azure.com/org"):
            result = await syncer.sync()

        assert len(result.errors) == 1
        assert _deleted_names(ledger) == {"Good/work-items/2"}
        assert "Bad/work-items/9" in _ledger_names(db_session, inst)

    @pytest.mark.parametrize("prior_cursor", [None, T0])
    async def test_failed_project_does_not_advance_cursor(self, db_session, ledger, prior_cursor):
        inst = _make_instance(
            db_session,
            "azure_devops",
            {"organization": "org", "projects": ["Good", "Bad"], "source_types": ["work_items"]},
        )
        syncer = AzureDevOpsSyncer(inst)

        async def fake_work_items(**kwargs: Any) -> tuple[int, datetime | None]:
            if kwargs["project"] == "Bad":
                raise RuntimeError("Bad unavailable")
            return 1, T1

        syncer._sync_work_items = fake_work_items
        syncer._save_delta_cursor = AsyncMock()
        with (
            patch.object(AzureDevOpsSyncer, "_base_url", return_value="https://dev.azure.com/org"),
            patch.object(AzureDevOpsSyncer, "_get_delta_cursor", return_value=prior_cursor),
        ):
            result = await syncer.sync()

        assert len(result.errors) == 1
        syncer._save_delta_cursor.assert_not_called()

    async def test_complete_run_advances_cursor(self, db_session, ledger):
        inst = _make_instance(
            db_session,
            "azure_devops",
            {"organization": "org", "projects": ["Good"], "source_types": ["work_items"]},
        )
        syncer = AzureDevOpsSyncer(inst)

        async def fake_work_items(**kwargs: Any) -> tuple[int, datetime | None]:
            return 1, T1

        syncer._sync_work_items = fake_work_items
        syncer._save_delta_cursor = AsyncMock()
        with (
            patch.object(AzureDevOpsSyncer, "_base_url", return_value="https://dev.azure.com/org"),
            patch.object(AzureDevOpsSyncer, "_get_delta_cursor", return_value=T0),
        ):
            result = await syncer.sync()

        assert result.errors == []
        syncer._save_delta_cursor.assert_awaited_once_with(T1)


class TestAzureDevOpsSourceTypes:
    @pytest.mark.parametrize(
        ("enabled", "unlisted_name", "unlisted_type"),
        [
            ("wiki", "Proj/work-items/7", "ado_work_item"),
            ("work_items", "Proj/wiki/Docs/Runbook", "ado_wiki"),
        ],
    )
    async def test_disabled_source_type_is_not_reconciled(
        self, db_session, ledger, enabled, unlisted_name, unlisted_type
    ):
        inst = _make_instance(
            db_session,
            "azure_devops",
            {"organization": "org", "projects": ["Proj"], "source_types": [enabled]},
        )
        record_item(
            connector_instance_id=inst.id,
            source_name=unlisted_name,
            source_type=unlisted_type,
            content_hash="h",
            seen_at=datetime.utcnow() - timedelta(hours=1),
        )
        syncer = AzureDevOpsSyncer(inst)

        async def fake_work_items(**kwargs: Any) -> tuple[int, datetime | None]:
            return 0, None

        async def fake_wikis(**kwargs: Any) -> tuple[int, datetime | None, bool]:
            return 0, None, True

        syncer._sync_work_items = fake_work_items
        syncer._sync_wikis = fake_wikis
        syncer._save_delta_cursor = AsyncMock()
        with (
            patch.object(AzureDevOpsSyncer, "_base_url", return_value="https://dev.azure.com/org"),
            patch.object(AzureDevOpsSyncer, "_get_delta_cursor", return_value=None),
        ):
            result = await syncer.sync()

        assert result.errors == []
        assert _deleted_names(ledger) == set()
        assert unlisted_name in _ledger_names(db_session, inst)


def _wiki_transport(pages_status: int, wiki: dict[str, str] | None = None) -> httpx.MockTransport:
    listed_wiki = wiki or {"id": "w1", "name": "Docs"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/_apis/wiki/wikis"):
            return httpx.Response(200, json={"value": [listed_wiki]})
        if request.url.path.endswith("/_apis/wiki/wikis/w1/pages"):
            return httpx.Response(pages_status, json={"message": "unavailable"})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


class TestAzureDevOpsWikiFetchFailure:
    async def _run(self, db_session, pages_status: int, wiki: dict[str, str] | None = None):
        inst = _make_instance(
            db_session,
            "azure_devops",
            {"organization": "org", "projects": ["Proj"], "source_types": ["wiki"]},
        )
        record_item(
            connector_instance_id=inst.id,
            source_name="Proj/wiki/Docs/Runbook",
            source_type="ado_wiki",
            content_hash="h",
            seen_at=datetime.utcnow() - timedelta(hours=1),
        )
        syncer = AzureDevOpsSyncer(inst)
        syncer._save_delta_cursor = AsyncMock()
        real_client = httpx.AsyncClient
        transport = _wiki_transport(pages_status, wiki)
        with (
            patch.object(AzureDevOpsSyncer, "_base_url", return_value="https://dev.azure.com/org"),
            patch.object(AzureDevOpsSyncer, "_get_delta_cursor", return_value=None),
            patch(
                "app.connectors.syncers.azure_devops.httpx.AsyncClient",
                lambda **kwargs: real_client(transport=transport, **kwargs),
            ),
        ):
            result = await syncer.sync()
        return inst, syncer, result

    async def test_failed_page_fetch_keeps_wiki_pages_and_cursor(self, db_session, ledger):
        inst, syncer, result = await self._run(db_session, pages_status=500)

        assert len(result.errors) == 1
        assert _deleted_names(ledger) == set()
        assert "Proj/wiki/Docs/Runbook" in _ledger_names(db_session, inst)
        syncer._save_delta_cursor.assert_not_called()

    async def test_missing_page_tree_skips_wiki_reconcile(self, db_session, ledger):
        inst, syncer, result = await self._run(db_session, pages_status=404)

        assert result.errors == []
        assert _deleted_names(ledger) == set()
        assert "Proj/wiki/Docs/Runbook" in _ledger_names(db_session, inst)
        syncer._save_delta_cursor.assert_awaited_once()

    async def test_wiki_without_id_skips_wiki_reconcile(self, db_session, ledger):
        inst, _syncer, result = await self._run(db_session, pages_status=200, wiki={"name": "Docs"})

        assert result.errors == []
        assert _deleted_names(ledger) == set()
        assert "Proj/wiki/Docs/Runbook" in _ledger_names(db_session, inst)


class TestOneNoteSkippedSection:
    async def test_section_without_ids_keeps_its_pages(self, db_session, ledger):
        inst = _make_instance(
            db_session,
            "onenote",
            {
                "onenote_sections": [
                    {"owner": "me", "notebook_id": "nb", "section_id": "s1"},
                    {"owner": "me", "notebook_id": "nb"},
                ]
            },
        )
        old = datetime.utcnow() - timedelta(hours=1)
        for name in ("me/nb/s1/p1", "me/nb/s1/p2", "me/nb/s2/p9"):
            record_item(
                connector_instance_id=inst.id,
                source_name=name,
                source_type="onenote_page",
                content_hash="h",
                seen_at=old,
            )
        syncer = OneNoteSyncer(inst)

        async def fake_section_pages(**kwargs: Any) -> tuple[int, str | None]:
            await syncer._ingest_if_changed(
                source_name="me/nb/s1/p1",
                source_type="onenote_page",
                text="page 1",
                seen_at=kwargs["seen_at"],
            )
            return 1, None

        syncer._sync_section_pages = fake_section_pages
        settings = MagicMock(m365_onenote_enabled=True)
        testing_session = sessionmaker(bind=db_session.get_bind(), autoflush=False, autocommit=False)
        with (
            patch("app.connectors.syncers.onenote.SessionLocal", testing_session),
            patch("app.connectors.syncers.onenote.get_settings", return_value=settings),
            patch("app.connectors.syncers.onenote.graph_client_for_instance"),
        ):
            await syncer.sync()

        assert _deleted_names(ledger) == {"me/nb/s1/p2"}
        assert "me/nb/s2/p9" in _ledger_names(db_session, inst)
