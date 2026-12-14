"""CF-1: legacy BaseSyncer adapter (emit documents, fetch-time touch, staged cursors, units)."""

from __future__ import annotations

import json
from collections.abc import Generator
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.connectors.delta import compute_hash, get_cursor
from app.connectors.framework import attempts
from app.connectors.framework.fetch import run_attempt
from app.connectors.framework.legacy import LegacySyncerConnector
from app.connectors.framework.models import CheckpointDone, ConnectorFailure, DocumentBatch
from app.connectors.framework.registry import build_connector
from app.connectors.framework.runner import ConnectorRunner
from app.connectors.native.jira import JiraConnector
from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.connectors.syncers.github import GitHubSyncer
from app.models.db import ConnectorSyncItem
from tests.connector_framework_helpers import make_instance

NOW = datetime(2026, 12, 1, 12, 0, 0)
T1 = datetime(2026, 11, 30, 8, 0, 0)


@pytest.fixture
def shared_sessions(test_engine) -> Generator[MagicMock, None, None]:
    """Point legacy ledger helpers at the test DB; mock embeddings and chunk deletes."""
    session_factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    delete_chunks = MagicMock(return_value=0)
    with (
        patch("app.connectors.delta.SessionLocal", session_factory),
        patch("app.connectors.framework.index.ingest_text_content", return_value=1),
        patch("app.connectors.syncers.base.delete_chunks_by_source", delete_chunks),
    ):
        yield delete_chunks


def _seed(db_session, inst, name: str, seen: datetime, source_type: str = "jira_issue") -> None:
    db_session.add(
        ConnectorSyncItem(
            connector_instance_id=inst.id,
            source_name=name,
            source_type=source_type,
            content_hash=compute_hash("old"),
            last_seen_at=seen,
        )
    )
    db_session.commit()


def _ledger(db_session, inst) -> dict[str, ConnectorSyncItem]:
    db_session.expire_all()
    rows = db_session.scalars(
        select(ConnectorSyncItem).where(ConnectorSyncItem.connector_instance_id == inst.id)
    ).all()
    return {row.source_name: row for row in rows}


class MixedSyncer(BaseSyncer):
    async def sync(self) -> SyncResult:
        await self._ingest_text(text="hello", source_name="general/1", source_type="slack_message")
        await self._ingest_if_changed(source_name="ALPHA/1", source_type="jira_issue", text="issue", seen_at=NOW)
        return SyncResult(items_synced=2, errors=["BETA: unavailable"])

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        return SyncResult()


class ReconcilingSyncer(BaseSyncer):
    async def sync(self) -> SyncResult:
        run_started_at = NOW
        await self._ingest_if_changed(source_name="ALPHA/1", source_type="jira_issue", text="new", seen_at=run_started_at)
        await self._reconcile_deletes(run_started_at=run_started_at, source_type="jira_issue")
        await self._save_delta_cursor(T1)
        return SyncResult(items_synced=1)

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        return SyncResult()


class UnitSyncer(BaseSyncer):
    def __init__(self, instance, fail_once: str | None = None) -> None:
        super().__init__(instance)
        self.fail_once = fail_once
        self.units_run: list[str] = []

    def checkpoint_units(self) -> list[str]:
        return ["o/r1", "o/r2"]

    async def sync_unit(self, unit: str) -> SyncResult:
        self.units_run.append(unit)
        if unit == self.fail_once:
            self.fail_once = None
            raise RuntimeError(f"{unit} clone timeout")
        await self._ingest_text(text=f"readme {unit}", source_name=f"{unit}/README.md", source_type="document")
        return SyncResult(items_synced=1)

    async def sync(self) -> SyncResult:
        raise AssertionError("unit syncers run per unit")

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        return SyncResult()


class TestLegacyAdapter:
    async def test_emits_documents_and_failures(self, db_session, shared_sessions):
        inst = make_instance(db_session)
        runner = ConnectorRunner(LegacySyncerConnector(MixedSyncer(inst)), batch_size=10)

        items = [item async for item in runner.run(None, NOW, LegacySyncerConnector.checkpoint_model())]

        batch = next(item for item in items if isinstance(item, DocumentBatch))
        failure = next(item for item in items if isinstance(item, ConnectorFailure))
        assert [(d.source_name, d.ledger) for d in batch.documents] == [("general/1", False), ("ALPHA/1", True)]
        assert batch.documents[1].seen_at == NOW
        assert failure.message == "BETA: unavailable"
        assert isinstance(items[-1], CheckpointDone)
        assert items[-1].checkpoint.has_more is False

    async def test_ledger_rows_are_touched_at_fetch_time(self, db_session, shared_sessions):
        inst = make_instance(db_session)
        _seed(db_session, inst, "ALPHA/1", NOW - timedelta(days=3))
        runner = ConnectorRunner(LegacySyncerConnector(MixedSyncer(inst)), batch_size=10)

        [item async for item in runner.run(None, NOW, LegacySyncerConnector.checkpoint_model())]

        assert _ledger(db_session, inst)["ALPHA/1"].last_seen_at == NOW

    async def test_legacy_reconcile_stays_correct_and_cursor_is_staged(self, db_session, shared_sessions):
        inst = make_instance(db_session)
        _seed(db_session, inst, "ALPHA/1", NOW - timedelta(days=3))
        _seed(db_session, inst, "ALPHA/2", NOW - timedelta(days=3))
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        status = await run_attempt(db_session, attempt.id, connector=LegacySyncerConnector(ReconcilingSyncer(inst)))

        assert status == "completed"
        assert {call.kwargs["source_name"] for call in shared_sessions.call_args_list} == {"ALPHA/2"}
        ledger = _ledger(db_session, inst)
        assert set(ledger) == {"ALPHA/1"}
        assert ledger["ALPHA/1"].content_hash == compute_hash("new")
        db_session.refresh(inst)
        assert get_cursor(inst) == T1

    async def test_staged_cursor_is_dropped_when_indexing_fails(self, db_session, test_engine):
        inst = make_instance(db_session)
        session_factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        with (
            patch("app.connectors.delta.SessionLocal", session_factory),
            patch("app.connectors.syncers.base.delete_chunks_by_source", MagicMock(return_value=0)),
            patch(
                "app.connectors.framework.index.ingest_text_content",
                side_effect=ConnectionError("embeddings down"),
            ),
        ):
            with pytest.raises(ConnectionError):
                await run_attempt(db_session, attempt.id, connector=LegacySyncerConnector(ReconcilingSyncer(inst)))

        db_session.refresh(inst)
        assert inst.sync_cursor is None

    async def test_units_checkpoint_and_resume(self, db_session, shared_sessions):
        inst = make_instance(db_session, connector_id="github", config={"repos": ["o/r1", "o/r2"]})
        syncer = UnitSyncer(inst, fail_once="o/r2")
        connector = LegacySyncerConnector(syncer)
        first = attempts.start_attempt(db_session, inst.id, now=NOW)

        with pytest.raises(RuntimeError, match="clone timeout"):
            await run_attempt(db_session, first.id, connector=connector)

        second = attempts.start_attempt(db_session, inst.id, now=NOW + timedelta(minutes=5))
        assert json.loads(second.checkpoint_json)["units_remaining"] == ["o/r2"]
        status = await run_attempt(db_session, second.id, connector=LegacySyncerConnector(syncer))

        assert status == "completed"
        assert syncer.units_run == ["o/r1", "o/r2", "o/r2"]

    def test_github_exposes_repos_as_units(self, db_session):
        inst = make_instance(db_session, connector_id="github", config={"repos": ["o/r1", "o/r2", "o/r1"]})

        assert GitHubSyncer(inst).checkpoint_units() == ["o/r1", "o/r2"]


class TestRegistry:
    def test_jira_uses_the_native_connector(self, db_session):
        inst = make_instance(db_session)

        assert isinstance(build_connector(inst), JiraConnector)

    def test_other_connectors_use_the_legacy_adapter(self, db_session):
        inst = make_instance(db_session, connector_id="slack", config={"channels": ["general"]})

        assert isinstance(build_connector(inst), LegacySyncerConnector)
