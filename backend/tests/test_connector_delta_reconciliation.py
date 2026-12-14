"""EKR-004: delta syncs must not delete evidence they did not re-list."""

from __future__ import annotations

import json
from collections.abc import Generator
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.connectors.crypto import encrypt_auth_data
from app.connectors.delta import get_scoped_sync_state, record_item
from app.connectors.syncers.azure_devops import AzureDevOpsSyncer
from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.connectors.syncers.confluence import ConfluenceSyncer
from app.connectors.syncers.jira import JiraSyncer
from app.connectors.syncers.onenote import OneNoteSyncer
from app.models.db import ConnectorInstance, ConnectorSyncItem

T0 = datetime(2026, 11, 1, 9, 0, 0)
T1 = datetime(2026, 11, 2, 9, 0, 0)


class FakeScopedProvider:
    """Serves items per scope and honours an updated-since filter like JQL or CQL."""

    def __init__(self, items: dict[str, dict[str, datetime]]) -> None:
        self.items = items
        self.failing: set[str] = set()
        self.calls: list[tuple[str, datetime | None]] = []

    def bind(self, syncer: BaseSyncer, *, source_type: str, scope_kwarg: str):
        async def fake_sync_scope(**kwargs: Any) -> tuple[int, datetime | None]:
            scope = kwargs[scope_kwarg]
            since = kwargs["updated_since"]
            self.calls.append((scope, since))
            if scope in self.failing:
                raise RuntimeError(f"{scope} unavailable")
            count = 0
            latest = since
            for item_id, updated_at in sorted(self.items.get(scope, {}).items()):
                if since is not None and updated_at < since:
                    continue
                count += await syncer._ingest_if_changed(
                    source_name=f"{scope}/{item_id}",
                    source_type=source_type,
                    text=f"{item_id} {updated_at.isoformat()}",
                    external_updated_at=updated_at,
                    seen_at=kwargs["seen_at"],
                )
                if latest is None or updated_at > latest:
                    latest = updated_at
            return count, latest

        return fake_sync_scope


CONNECTORS = {
    "jira": {
        "syncer": JiraSyncer,
        "source_type": "jira_issue",
        "scope_kwarg": "project_key",
        "method": "_sync_project",
        "config_key": "projects",
    },
    "confluence": {
        "syncer": ConfluenceSyncer,
        "source_type": "confluence_page",
        "scope_kwarg": "space_key",
        "method": "_sync_space",
        "config_key": "spaces",
    },
}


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


def _set_scopes(db_session: Session, inst: ConnectorInstance, kind: str, scopes: list[str], **extra: Any) -> None:
    config = dict(inst.config)
    config[CONNECTORS[kind]["config_key"]] = scopes
    config.update(extra)
    inst.config = config
    db_session.commit()


async def _run(db_session: Session, inst: ConnectorInstance, kind: str, provider: FakeScopedProvider) -> SyncResult:
    db_session.refresh(inst)
    spec = CONNECTORS[kind]
    syncer = spec["syncer"](inst)
    setattr(
        syncer,
        spec["method"],
        provider.bind(syncer, source_type=spec["source_type"], scope_kwarg=spec["scope_kwarg"]),
    )
    return await syncer.sync()


def _ledger_names(db_session: Session, inst: ConnectorInstance) -> set[str]:
    db_session.expire_all()
    rows = db_session.scalars(
        select(ConnectorSyncItem).where(ConnectorSyncItem.connector_instance_id == inst.id)
    ).all()
    return {row.source_name for row in rows}


def _deleted_names(delete_chunks: MagicMock) -> set[str]:
    return {call.kwargs["source_name"] for call in delete_chunks.call_args_list}


@pytest.mark.parametrize("kind", ["jira", "confluence"])
class TestScopedDeltaSync:
    async def test_delta_run_keeps_unchanged_items(self, kind, db_session, ledger):
        inst = _make_instance(db_session, kind, {CONNECTORS[kind]["config_key"]: ["ALPHA"]})
        older = T0 - timedelta(days=1)
        provider = FakeScopedProvider({"ALPHA": {"1": older, "2": T0, "3": older}})
        await _run(db_session, inst, kind, provider)

        provider.items["ALPHA"]["2"] = T1
        await _run(db_session, inst, kind, provider)

        assert provider.calls[-1] == ("ALPHA", T0)
        assert _deleted_names(ledger) == set()
        assert _ledger_names(db_session, inst) == {"ALPHA/1", "ALPHA/2", "ALPHA/3"}

    async def test_complete_snapshot_removes_upstream_deleted_item(self, kind, db_session, ledger):
        inst = _make_instance(db_session, kind, {CONNECTORS[kind]["config_key"]: ["ALPHA"]})
        provider = FakeScopedProvider({"ALPHA": {"1": T0, "2": T0, "3": T0}})
        await _run(db_session, inst, kind, provider)

        del provider.items["ALPHA"]["3"]
        _set_scopes(db_session, inst, kind, ["ALPHA"], full_reconcile_interval_hours=0)
        await _run(db_session, inst, kind, provider)

        assert provider.calls[-1] == ("ALPHA", None)
        assert _deleted_names(ledger) == {"ALPHA/3"}
        assert _ledger_names(db_session, inst) == {"ALPHA/1", "ALPHA/2"}

    async def test_failed_scope_keeps_items_and_cursor(self, kind, db_session, ledger):
        inst = _make_instance(db_session, kind, {CONNECTORS[kind]["config_key"]: ["ALPHA", "BETA"]})
        provider = FakeScopedProvider({"ALPHA": {"1": T0}, "BETA": {"1": T0, "2": T0}})
        await _run(db_session, inst, kind, provider)

        provider.items["ALPHA"]["1"] = T1
        provider.failing.add("BETA")
        _set_scopes(db_session, inst, kind, ["ALPHA", "BETA"], full_reconcile_interval_hours=0)
        result = await _run(db_session, inst, kind, provider)

        assert len(result.errors) == 1
        assert result.errors[0].startswith("BETA:")
        assert _deleted_names(ledger) == set()
        assert _ledger_names(db_session, inst) == {"ALPHA/1", "BETA/1", "BETA/2"}
        db_session.refresh(inst)
        state = get_scoped_sync_state(inst)
        assert state.scope_cursors["ALPHA"] == T1
        assert state.scope_cursors["BETA"] == T0

    async def test_failed_scope_is_retried_from_its_own_cursor(self, kind, db_session, ledger):
        inst = _make_instance(db_session, kind, {CONNECTORS[kind]["config_key"]: ["ALPHA", "BETA"]})
        provider = FakeScopedProvider({"ALPHA": {"1": T0}, "BETA": {"1": T0}})
        await _run(db_session, inst, kind, provider)

        provider.items["ALPHA"]["1"] = T1
        provider.failing.add("BETA")
        await _run(db_session, inst, kind, provider)

        provider.failing.clear()
        await _run(db_session, inst, kind, provider)

        assert ("BETA", T0) == provider.calls[-1]

    async def test_new_scope_gets_a_full_listing(self, kind, db_session, ledger):
        inst = _make_instance(db_session, kind, {CONNECTORS[kind]["config_key"]: ["ALPHA"]})
        provider = FakeScopedProvider({"ALPHA": {"1": T1}, "BETA": {"1": T0}})
        await _run(db_session, inst, kind, provider)

        _set_scopes(db_session, inst, kind, ["ALPHA", "BETA"])
        await _run(db_session, inst, kind, provider)

        assert ("BETA", None) in provider.calls
        assert "BETA/1" in _ledger_names(db_session, inst)

    async def test_removed_scope_is_cleaned_only_by_complete_snapshot(self, kind, db_session, ledger):
        inst = _make_instance(db_session, kind, {CONNECTORS[kind]["config_key"]: ["ALPHA", "BETA"]})
        provider = FakeScopedProvider({"ALPHA": {"1": T0}, "BETA": {"1": T0}})
        await _run(db_session, inst, kind, provider)

        _set_scopes(db_session, inst, kind, ["ALPHA"])
        await _run(db_session, inst, kind, provider)
        assert _deleted_names(ledger) == set()

        _set_scopes(db_session, inst, kind, ["ALPHA"], full_reconcile_interval_hours=0)
        await _run(db_session, inst, kind, provider)
        assert _deleted_names(ledger) == {"BETA/1"}
        db_session.refresh(inst)
        assert set(get_scoped_sync_state(inst).scope_cursors) == {"ALPHA"}

    async def test_full_snapshot_runs_when_interval_has_elapsed(self, kind, db_session, ledger):
        inst = _make_instance(db_session, kind, {CONNECTORS[kind]["config_key"]: ["ALPHA"]})
        provider = FakeScopedProvider({"ALPHA": {"1": T0}})
        await _run(db_session, inst, kind, provider)
        await _run(db_session, inst, kind, provider)
        assert provider.calls[-1] == ("ALPHA", T0)

        db_session.refresh(inst)
        state = json.loads(inst.sync_cursor)
        state["last_full_snapshot_at"] = (datetime.utcnow() - timedelta(hours=25)).isoformat()
        inst.sync_cursor = json.dumps(state)
        db_session.commit()
        await _run(db_session, inst, kind, provider)

        assert provider.calls[-1] == ("ALPHA", None)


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
        syncer = JiraSyncer(inst)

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
        syncer = JiraSyncer(inst)

        await syncer._reconcile_deletes(
            run_started_at=datetime.utcnow(),
            source_type="jira_issue",
            source_name_prefix="A_B/",
        )

        assert _deleted_names(ledger) == {"A_B/1"}


class TestJiraCommentFailure:
    async def test_comment_fetch_failure_raises(self, db_session):
        inst = _make_instance(db_session, "jira", {"projects": ["ALPHA"]})
        syncer = JiraSyncer(inst)
        response = MagicMock(status_code=500)
        response.raise_for_status.side_effect = RuntimeError("500 from Jira")
        client = MagicMock(get=AsyncMock(return_value=response))

        with pytest.raises(RuntimeError, match="500 from Jira"):
            await syncer._fetch_comments(client, "https://example.atlassian.net", "ALPHA-1")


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
            patch("app.connectors.syncers.onenote.acquire_graph_token_for_instance", AsyncMock(return_value="t")),
            patch("app.connectors.syncers.onenote.GraphClient"),
        ):
            await syncer.sync()

        assert _deleted_names(ledger) == {"me/nb/s1/p2"}
        assert "me/nb/s2/p9" in _ledger_names(db_session, inst)
