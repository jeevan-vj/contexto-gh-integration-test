"""CF-1: attempt windows, checkpoint resume rules, staged cursors and atomic finalize."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.framework import attempts
from app.connectors.framework.models import ConnectorCheckpoint, ConnectorFailure
from app.connectors.sync_lock import SyncConflictError
from app.models.db import ConnectorInstance, ConnectorSyncError, SyncLog
from tests.connector_framework_helpers import make_instance

NOW = datetime(2026, 12, 1, 12, 0, 0)


def _finished(
    db: Session,
    inst: ConnectorInstance,
    *,
    status: str,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    checkpoint: str | None = None,
    config_hash: str | None = None,
    docs_fetched: int = 0,
    started_at: datetime | None = None,
) -> SyncLog:
    log = SyncLog(
        connector_instance_id=inst.id,
        sync_type="full",
        status=status,
        window_start=window_start,
        window_end=window_end,
        checkpoint_json=checkpoint,
        config_hash=config_hash if config_hash is not None else attempts.compute_config_hash(inst.config),
        docs_fetched=docs_fetched,
        started_at=started_at or NOW - timedelta(hours=1),
        completed_at=(started_at or NOW - timedelta(hours=1)) + timedelta(minutes=5),
    )
    db.add(log)
    db.commit()
    return log


class TestConfigHash:
    def test_hash_ignores_key_order(self):
        assert attempts.compute_config_hash({"a": 1, "b": [1, 2]}) == attempts.compute_config_hash({"b": [1, 2], "a": 1})

    def test_hash_changes_with_config(self):
        assert attempts.compute_config_hash({"projects": ["A"]}) != attempts.compute_config_hash({"projects": ["B"]})


class TestAttemptPlanning:
    def test_first_attempt_has_open_window(self, db_session):
        inst = make_instance(db_session)

        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        assert attempt.status == "running"
        assert attempt.window_start is None
        assert attempt.window_end == NOW
        assert attempt.config_hash == attempts.compute_config_hash(inst.config)
        assert attempt.checkpoint_json is None

    def test_next_attempt_overlaps_last_successful_window(self, db_session):
        inst = make_instance(db_session)
        last_end = NOW - timedelta(hours=2)
        _finished(db_session, inst, status="completed", window_end=last_end)

        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        assert attempt.window_start == last_end - attempts.POLL_OVERLAP
        assert attempt.window_end == NOW

    def test_failed_attempt_with_checkpoint_is_resumed(self, db_session):
        inst = make_instance(db_session)
        failed_end = NOW - timedelta(minutes=30)
        _finished(
            db_session,
            inst,
            status="failed",
            window_end=failed_end,
            checkpoint='{"has_more": true, "page": 3}',
            docs_fetched=40,
        )

        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        assert attempt.window_end == failed_end
        assert json.loads(attempt.checkpoint_json) == {"has_more": True, "page": 3}

    def test_canceled_attempt_is_resumed(self, db_session):
        inst = make_instance(db_session)
        _finished(
            db_session,
            inst,
            status="canceled",
            window_end=NOW - timedelta(minutes=5),
            checkpoint='{"has_more": true, "page": 1}',
            docs_fetched=5,
        )

        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        assert attempt.checkpoint_json == '{"has_more": true, "page": 1}'

    def test_config_change_starts_fresh(self, db_session):
        inst = make_instance(db_session)
        _finished(
            db_session,
            inst,
            status="failed",
            window_end=NOW - timedelta(minutes=30),
            checkpoint='{"has_more": true, "page": 3}',
            config_hash="different",
            docs_fetched=40,
        )

        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        assert attempt.checkpoint_json is None
        assert attempt.window_end == NOW

    def test_completed_attempt_is_not_resumed(self, db_session):
        inst = make_instance(db_session)
        _finished(
            db_session,
            inst,
            status="completed",
            window_end=NOW - timedelta(minutes=30),
            checkpoint='{"has_more": false, "page": 3}',
        )

        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        assert attempt.checkpoint_json is None

    def test_repeated_failures_without_progress_start_fresh(self, db_session):
        inst = make_instance(db_session)
        failed_end = NOW - timedelta(hours=1)
        for minutes in (30, 20, 10):
            _finished(
                db_session,
                inst,
                status="failed",
                window_end=failed_end,
                checkpoint='{"has_more": true, "page": 2}',
                docs_fetched=0,
                started_at=NOW - timedelta(minutes=minutes),
            )

        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        assert attempt.checkpoint_json is None
        assert attempt.window_end == NOW

    def test_running_attempt_conflicts(self, db_session):
        inst = make_instance(db_session)
        attempts.start_attempt(db_session, inst.id, now=NOW)

        with pytest.raises(SyncConflictError):
            attempts.start_attempt(db_session, inst.id, now=NOW)

    def test_webhook_attempts_do_not_affect_the_window(self, db_session):
        inst = make_instance(db_session)
        last_end = NOW - timedelta(hours=2)
        _finished(db_session, inst, status="completed", window_end=last_end)
        db_session.add(
            SyncLog(
                connector_instance_id=inst.id,
                sync_type="webhook",
                status="failed",
                started_at=NOW - timedelta(minutes=1),
            )
        )
        db_session.commit()

        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        assert attempt.window_start == last_end - attempts.POLL_OVERLAP


class TestFinalize:
    def test_pending_cursor_applies_only_when_attempt_completes(self, db_session):
        inst = make_instance(db_session)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.stage_pending_cursor(db_session, attempt.id, '{"last_synced_at": "2026-12-01T11:00:00+00:00"}')
        db_session.refresh(inst)
        assert inst.sync_cursor is None

        attempts.mark_fetch_complete(db_session, attempt.id)
        status = attempts.try_finalize(db_session, attempt.id)

        db_session.refresh(inst)
        assert status == "completed"
        assert inst.sync_cursor == '{"last_synced_at": "2026-12-01T11:00:00+00:00"}'
        assert inst.last_sync_at is not None

    def test_failed_attempt_keeps_previous_cursor(self, db_session):
        inst = make_instance(db_session)
        inst.sync_cursor = '{"last_synced_at": "2026-11-01T00:00:00+00:00"}'
        db_session.commit()
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.stage_pending_cursor(db_session, attempt.id, '{"last_synced_at": "2026-12-01T11:00:00+00:00"}')

        attempts.fail_attempt(db_session, attempt.id, error="provider timeout", permanent=False)

        db_session.refresh(inst)
        assert inst.sync_cursor == '{"last_synced_at": "2026-11-01T00:00:00+00:00"}'
        assert inst.status == "active"

    def test_permanent_failure_marks_instance_error(self, db_session):
        inst = make_instance(db_session)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        attempts.fail_attempt(db_session, attempt.id, error="401 unauthorized", permanent=True)

        db_session.refresh(inst)
        log = db_session.get(SyncLog, attempt.id)
        assert log.status == "failed"
        assert inst.status == "error"

    def test_finalize_waits_for_pending_batches(self, db_session):
        inst = make_instance(db_session)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.mark_batch_queued(db_session, attempt.id)
        attempts.mark_batch_queued(db_session, attempt.id)
        attempts.mark_batch_done(db_session, attempt.id, indexed=3)
        attempts.mark_fetch_complete(db_session, attempt.id)

        assert attempts.try_finalize(db_session, attempt.id) is None

        attempts.mark_batch_done(db_session, attempt.id, indexed=2)
        assert attempts.try_finalize(db_session, attempt.id) == "completed"
        log = db_session.get(SyncLog, attempt.id)
        assert log.items_synced == 5

    def test_finalize_runs_once(self, db_session):
        inst = make_instance(db_session)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.mark_fetch_complete(db_session, attempt.id)

        assert attempts.try_finalize(db_session, attempt.id) == "completed"
        assert attempts.try_finalize(db_session, attempt.id) is None

    def test_failures_complete_with_errors(self, db_session):
        inst = make_instance(db_session)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.record_failure(db_session, attempt.id, ConnectorFailure(source_name="A/1", message="bad comment"))
        attempts.mark_fetch_complete(db_session, attempt.id)

        assert attempts.try_finalize(db_session, attempt.id) == "completed_with_errors"
        log = db_session.get(SyncLog, attempt.id)
        assert log.failure_count == 1
        assert "bad comment" in log.error_message

    def test_save_checkpoint_persists_json(self, db_session):
        inst = make_instance(db_session)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        attempts.save_checkpoint(db_session, attempt.id, ConnectorCheckpoint(has_more=True))

        log = db_session.get(SyncLog, attempt.id)
        assert json.loads(log.checkpoint_json) == {"has_more": True}


class TestEntityFailures:
    def test_failure_rows_carry_tenant_and_instance(self, db_session):
        inst = make_instance(db_session, tenant_id=7)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        attempts.record_failure(db_session, attempt.id, ConnectorFailure(entity_id="project:BETA", message="404"))

        row = db_session.scalar(select(ConnectorSyncError))
        assert row.tenant_id == 7
        assert row.connector_instance_id == inst.id
        assert row.entity_id == "project:BETA"
        assert row.resolved_at is None

    def test_entity_backfill_uses_the_failed_attempt_window_start(self, db_session):
        inst = make_instance(db_session)
        failed_start = NOW - timedelta(days=1)
        log = _finished(db_session, inst, status="completed_with_errors", window_start=failed_start, window_end=NOW)
        attempts.record_failure(db_session, log.id, ConnectorFailure(entity_id="project:BETA", message="404"))

        assert attempts.entity_backfill(db_session, inst.id) == {"project:BETA": failed_start}

    def test_clean_attempt_resolves_previous_entity_failures(self, db_session):
        inst = make_instance(db_session)
        old = _finished(db_session, inst, status="completed_with_errors", window_end=NOW - timedelta(hours=1))
        attempts.record_failure(db_session, old.id, ConnectorFailure(entity_id="project:BETA", message="404"))

        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.mark_fetch_complete(db_session, attempt.id)
        attempts.try_finalize(db_session, attempt.id)

        assert attempts.entity_backfill(db_session, inst.id) == {}

    def test_entity_failing_again_stays_unresolved(self, db_session):
        inst = make_instance(db_session)
        first_start = NOW - timedelta(days=2)
        old = _finished(
            db_session,
            inst,
            status="completed_with_errors",
            window_start=first_start,
            window_end=NOW - timedelta(hours=1),
        )
        attempts.record_failure(db_session, old.id, ConnectorFailure(entity_id="project:BETA", message="404"))

        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.record_failure(db_session, attempt.id, ConnectorFailure(entity_id="project:BETA", message="404"))
        attempts.mark_fetch_complete(db_session, attempt.id)
        attempts.try_finalize(db_session, attempt.id)

        assert attempts.entity_backfill(db_session, inst.id) == {"project:BETA": first_start}
