"""CF-4: prune runs under the instance lock, records why it skipped, and stays out of attempt logic."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select

from app.connectors.framework import attempts
from app.connectors.framework.coordination import InMemoryCoordinator
from app.connectors.framework.interfaces import SlimConnector
from app.connectors.framework.models import SlimDocument
from app.connectors.framework.prune import PRUNE_RETRY_AFTER, prune_instance_by_id, run_prune
from app.connectors.framework.scheduler import dispatch_due_prunes, should_sync
from app.models.db import ConnectorSyncItem, SyncLog
from app.timeutil import utc_now_naive
from tests.connector_framework_helpers import PagedConnector, make_instance

NOW = datetime(2026, 12, 1, 12, 0, 0)


class SlimFake(PagedConnector, SlimConnector):
    slim_source_types = frozenset({"jira_issue"})

    def __init__(self, listed: list[str], *, fail: bool = False, during_listing: Callable[[], None] | None = None):
        super().__init__([[]])
        self.listed = listed
        self.fail = fail
        self.during_listing = during_listing
        self.listings = 0

    async def list_slim_documents(self) -> AsyncIterator[list[SlimDocument]]:
        self.listings += 1
        if self.during_listing:
            self.during_listing()
        if self.fail:
            raise RuntimeError("search returned 503")
        yield [SlimDocument(source_name=name, source_type="jira_issue") for name in self.listed]


@pytest.fixture
def delete_chunks():
    mock = MagicMock(return_value=1)
    with patch("app.connectors.framework.prune.delete_chunks_by_source", mock):
        yield mock


def _ledger(db, inst, *names: str, seen: datetime | None = None) -> None:
    for name in names:
        db.add(
            ConnectorSyncItem(
                connector_instance_id=inst.id,
                source_name=name,
                source_type="jira_issue",
                content_hash="h",
                last_seen_at=seen or NOW - timedelta(days=3),
            )
        )
    db.commit()


def _prune_logs(db, inst) -> list[SyncLog]:
    db.expire_all()
    return list(db.scalars(select(SyncLog).where(SyncLog.connector_instance_id == inst.id, SyncLog.sync_type == "prune")))


class TestRunPrune:
    async def test_success_writes_a_prune_log_and_keeps_sync_timestamps(self, db_session, delete_chunks):
        inst = make_instance(db_session)
        inst.last_sync_at = NOW - timedelta(hours=2)
        db_session.commit()
        _ledger(db_session, inst, "ALPHA/1", "ALPHA/gone")

        result = await run_prune(db_session, inst, SlimFake(["ALPHA/1"]), now=NOW)

        assert result == {"status": "completed", "instance_id": inst.id, "removed": 1, "listed": 1, "reason": None}
        [log] = _prune_logs(db_session, inst)
        assert log.status == "completed"
        assert log.items_synced == 1
        assert log.completed_at is not None
        db_session.refresh(inst)
        assert inst.last_pruned_at == NOW
        assert inst.last_sync_at == NOW - timedelta(hours=2)

    async def test_guard_skip_is_recorded_and_deletes_nothing(self, db_session, delete_chunks):
        inst = make_instance(db_session)
        _ledger(db_session, inst, "ALPHA/1")

        result = await run_prune(db_session, inst, SlimFake([]), now=NOW)

        assert result["status"] == "skipped"
        assert "empty listing" in result["reason"]
        [log] = _prune_logs(db_session, inst)
        assert log.status == "completed_with_errors"
        assert "empty listing" in log.error_message
        delete_chunks.assert_not_called()
        db_session.refresh(inst)
        assert inst.last_pruned_at is None

    async def test_listing_failure_is_recorded(self, db_session, delete_chunks):
        inst = make_instance(db_session)
        _ledger(db_session, inst, "ALPHA/1")

        result = await run_prune(db_session, inst, SlimFake(["ALPHA/1"], fail=True), now=NOW)

        assert result["status"] == "skipped"
        assert "503" in _prune_logs(db_session, inst)[0].error_message

    async def test_does_not_run_while_a_sync_attempt_runs(self, db_session, delete_chunks):
        inst = make_instance(db_session)
        attempts.start_attempt(db_session, inst.id, now=NOW)
        connector = SlimFake(["ALPHA/1"])

        result = await run_prune(db_session, inst, connector, now=NOW)

        assert result["status"] == "skipped"
        assert result["reason"] == "sync running"
        assert connector.listings == 0
        assert _prune_logs(db_session, inst) == []

    async def test_holds_the_instance_lock_while_listing(self, db_session, delete_chunks):
        inst = make_instance(db_session)
        conflicts: list[bool] = []

        def try_sync() -> None:
            try:
                attempts.start_attempt(db_session, inst.id)
            except attempts.SyncConflictError:
                conflicts.append(True)

        await run_prune(db_session, inst, SlimFake(["ALPHA/1"], during_listing=try_sync), now=NOW)

        assert conflicts == [True]

    async def test_item_seen_after_the_listing_started_is_kept(self, db_session, delete_chunks):
        inst = make_instance(db_session)

        def webhook_ingests_new_issue() -> None:
            _ledger(db_session, inst, "ALPHA/new", seen=utc_now_naive() + timedelta(seconds=1))

        result = await run_prune(
            db_session, inst, SlimFake(["ALPHA/1"], during_listing=webhook_ingests_new_issue), now=NOW
        )

        assert result["removed"] == 0
        names = db_session.scalars(select(ConnectorSyncItem.source_name)).all()
        assert names == ["ALPHA/new"]


class TestPruneById:
    async def test_builds_the_connector_from_the_instance(self, db_session, delete_chunks):
        inst = make_instance(db_session)
        _ledger(db_session, inst, "ALPHA/gone")
        factory = MagicMock(return_value=SlimFake([], fail=False))
        factory.return_value.listed = ["ALPHA/other"]

        result = await prune_instance_by_id(db_session, inst.id, connector_factory=factory)

        factory.assert_called_once()
        assert result["removed"] == 1

    async def test_skips_connectors_without_slim_listing(self, db_session, delete_chunks):
        inst = make_instance(db_session, connector_id="slack", config={"channels": ["c1"]})

        result = await prune_instance_by_id(db_session, inst.id, connector_factory=lambda i: PagedConnector([[]]))

        assert result == {"status": "skipped", "instance_id": inst.id, "reason": "connector has no slim listing"}

    @pytest.mark.parametrize("status", ["paused", "error"])
    async def test_skips_inactive_instances(self, db_session, delete_chunks, status):
        inst = make_instance(db_session, status=status)

        result = await prune_instance_by_id(db_session, inst.id, connector_factory=lambda i: SlimFake([]))

        assert result["status"] == "skipped"
        assert result["reason"] == f"instance is {status}"

    async def test_missing_instance(self, db_session):
        assert (await prune_instance_by_id(db_session, 999999))["reason"] == "instance not found"


class TestPruneLogsAreNotAttempts:
    async def test_prune_after_failed_attempt_does_not_block_resume(self, db_session, delete_chunks):
        inst = make_instance(db_session)
        failed = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.save_checkpoint(db_session, failed.id, PagedConnector([[]]).build_dummy_checkpoint())
        attempts.fail_attempt(db_session, failed.id, error="timeout", permanent=False)

        await run_prune(db_session, inst, SlimFake(["ALPHA/1"]), now=NOW)
        retry = attempts.start_attempt(db_session, inst.id, now=NOW + timedelta(minutes=10))

        assert retry.checkpoint_json is not None
        assert retry.window_end == failed.window_end

    async def test_prune_does_not_reset_failure_backoff(self, db_session, delete_chunks):
        inst = make_instance(db_session)
        inst.last_sync_at = NOW - timedelta(days=2)
        db_session.commit()
        failed = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.fail_attempt(db_session, failed.id, error="timeout", permanent=False)
        await run_prune(db_session, inst, SlimFake(["ALPHA/1"]), now=NOW)
        db_session.refresh(inst)

        failed_at = db_session.get(SyncLog, failed.id).completed_at.replace(tzinfo=None)
        assert not should_sync(db_session, inst, now=failed_at + timedelta(seconds=10), default_refresh_seconds=21600)

    async def test_prune_runs_cannot_be_canceled(self, db_session):
        inst = make_instance(db_session)
        db_session.add(SyncLog(connector_instance_id=inst.id, sync_type="prune", status="running", started_at=NOW))
        db_session.commit()

        assert attempts.request_cancel(db_session, inst.id) is None


class TestDispatchDuePrunes:
    def _dispatch(self, db, coordinator=None, limit=10):
        enqueued: list[int] = []
        dispatched = dispatch_due_prunes(
            db,
            coordinator=coordinator or InMemoryCoordinator(),
            enqueue=enqueued.append,
            now=NOW,
            limit=limit,
            fence_ttl_seconds=3600,
        )
        assert dispatched == enqueued
        return enqueued

    def test_dispatches_due_active_slim_instances(self, db_session):
        due = make_instance(db_session)
        recent = make_instance(db_session)
        recent.last_pruned_at = NOW - timedelta(hours=1)
        legacy = make_instance(db_session, connector_id="slack", config={"channels": ["c1"]})
        paused = make_instance(db_session, status="paused")
        db_session.commit()

        enqueued = self._dispatch(db_session)

        assert enqueued == [due.id]
        assert {recent.id, legacy.id, paused.id}.isdisjoint(enqueued)

    def test_never_while_a_run_is_in_progress(self, db_session):
        inst = make_instance(db_session)
        attempts.start_attempt(db_session, inst.id, now=NOW)

        assert self._dispatch(db_session) == []

    def test_waits_after_a_skipped_prune(self, db_session):
        inst = make_instance(db_session)
        db_session.add(
            SyncLog(
                connector_instance_id=inst.id,
                sync_type="prune",
                status="completed_with_errors",
                started_at=utc_now_naive() - PRUNE_RETRY_AFTER + timedelta(minutes=5),
                completed_at=utc_now_naive(),
            )
        )
        db_session.commit()

        assert self._dispatch(db_session) == []

    def test_prune_fence_is_separate_from_sync_fence(self, db_session):
        inst = make_instance(db_session)
        coordinator = InMemoryCoordinator()
        assert coordinator.set_fence(inst.id, ttl_seconds=3600)

        assert self._dispatch(db_session, coordinator) == [inst.id]
        assert self._dispatch(db_session, coordinator) == []
