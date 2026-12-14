"""CF-1: fetch loop (checkpoint per batch, crash resume, failure threshold, entrypoint)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.connectors.framework import attempts
from app.connectors.framework.fetch import run_attempt, run_connector_sync
from app.connectors.framework.models import ConnectorFailure
from app.connectors.sync_lock import PermanentSyncError
from app.models.db import ConnectorSyncItem, SyncLog
from tests.connector_framework_helpers import PagedConnector, doc, make_instance

NOW = datetime(2026, 12, 1, 12, 0, 0)


@pytest.fixture
def ingest():
    with patch("app.connectors.framework.index.ingest_text_content", return_value=1) as mock:
        yield mock


def _ledger_names(db_session, inst) -> set[str]:
    db_session.expire_all()
    rows = db_session.scalars(
        select(ConnectorSyncItem).where(ConnectorSyncItem.connector_instance_id == inst.id)
    ).all()
    return {row.source_name for row in rows}


class TestRunAttempt:
    async def test_indexes_all_pages_and_completes(self, db_session, ingest):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1"), doc("ALPHA/2")], [doc("ALPHA/3")]])
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        status = await run_attempt(db_session, attempt.id, connector=connector, batch_size=2)

        log = db_session.get(SyncLog, attempt.id)
        assert status == "completed"
        assert log.items_synced == 3
        assert log.docs_fetched == 3
        assert log.batches_queued == log.batches_done == 2
        assert json.loads(log.checkpoint_json) == {"has_more": False, "page": 2}
        assert connector.windows == [(None, NOW), (None, NOW)]
        assert _ledger_names(db_session, inst) == {"ALPHA/1", "ALPHA/2", "ALPHA/3"}

    async def test_crash_resumes_from_saved_checkpoint(self, db_session, ingest):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1")], [doc("ALPHA/2")], [doc("ALPHA/3")]], crash_on_page=1)
        first = attempts.start_attempt(db_session, inst.id, now=NOW)

        with pytest.raises(RuntimeError, match="provider timeout"):
            await run_attempt(db_session, first.id, connector=connector)

        failed = db_session.get(SyncLog, first.id)
        assert failed.status == "failed"
        assert json.loads(failed.checkpoint_json)["page"] == 1

        second = attempts.start_attempt(db_session, inst.id, now=NOW + timedelta(hours=1))
        assert second.window_end == NOW
        status = await run_attempt(db_session, second.id, connector=connector)

        assert status == "completed"
        assert connector.calls == [0, 1, 1, 2]
        assert _ledger_names(db_session, inst) == {"ALPHA/1", "ALPHA/2", "ALPHA/3"}

    async def test_failure_threshold_fails_the_attempt(self, db_session, ingest):
        inst = make_instance(db_session)
        failures = [ConnectorFailure(source_name=f"ALPHA/{i}", message="bad") for i in range(2, 6)]
        connector = PagedConnector([[doc("ALPHA/1"), *failures]])
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        with pytest.raises(RuntimeError, match="too many failures"):
            await run_attempt(db_session, attempt.id, connector=connector)

        log = db_session.get(SyncLog, attempt.id)
        assert log.status == "failed"
        assert log.failure_count == 4

    async def test_few_failures_complete_with_errors(self, db_session, ingest):
        inst = make_instance(db_session)
        documents = [doc(f"ALPHA/{i}") for i in range(30)]
        failures = [ConnectorFailure(source_name=f"ALPHA/x{i}", message="bad") for i in range(2)]
        connector = PagedConnector([[*documents, *failures]])
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        status = await run_attempt(db_session, attempt.id, connector=connector)

        assert status == "completed_with_errors"

    async def test_permanent_error_marks_instance_error(self, db_session, ingest):
        inst = make_instance(db_session)

        class Unauthorized(PagedConnector):
            async def load_from_checkpoint(self, start, end, checkpoint):
                raise PermanentSyncError("Jira returned 401")
                yield  # pragma: no cover

        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        with pytest.raises(PermanentSyncError):
            await run_attempt(db_session, attempt.id, connector=Unauthorized([[]]))

        db_session.refresh(inst)
        assert inst.status == "error"

    async def test_index_failures_count_toward_errors(self, db_session):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1"), doc("ALPHA/2")]])
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        def flaky(**kwargs):
            if kwargs["source_name"] == "ALPHA/1":
                raise ValueError("rejected")
            return 1

        with patch("app.connectors.framework.index.ingest_text_content", side_effect=flaky):
            status = await run_attempt(db_session, attempt.id, connector=connector)

        log = db_session.get(SyncLog, attempt.id)
        assert status == "completed_with_errors"
        assert log.failure_count == 1
        assert log.items_synced == 1


class TestRunConnectorSync:
    def test_entrypoint_runs_registered_connector(self, db_session, test_engine, ingest):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1")]])
        session_factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

        with (
            patch("app.connectors.framework.fetch.SessionLocal", session_factory),
            patch("app.connectors.framework.fetch.build_connector", return_value=connector),
        ):
            result = run_connector_sync(inst.id)

        assert result["status"] == "completed"
        assert result["instance_id"] == inst.id

    def test_entrypoint_skips_when_attempt_running(self, db_session, test_engine):
        inst = make_instance(db_session)
        attempts.start_attempt(db_session, inst.id, now=NOW)
        session_factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

        with patch("app.connectors.framework.fetch.SessionLocal", session_factory):
            result = run_connector_sync(inst.id)

        assert result == {"status": "skipped", "reason": "sync already running", "instance_id": inst.id}

    def test_entrypoint_skips_inactive_instance(self, db_session, test_engine):
        inst = make_instance(db_session, status="paused")
        session_factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

        with patch("app.connectors.framework.fetch.SessionLocal", session_factory):
            result = run_connector_sync(inst.id)

        assert result["status"] == "skipped"

    def test_entrypoint_returns_failed_for_permanent_errors(self, db_session, test_engine, ingest):
        inst = make_instance(db_session)
        session_factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

        class Unauthorized(PagedConnector):
            async def load_from_checkpoint(self, start, end, checkpoint):
                raise PermanentSyncError("Jira returned 401")
                yield  # pragma: no cover

        with (
            patch("app.connectors.framework.fetch.SessionLocal", session_factory),
            patch("app.connectors.framework.fetch.build_connector", return_value=Unauthorized([[]])),
        ):
            result = run_connector_sync(inst.id)

        assert result["status"] == "failed"
        assert result["permanent"] is True

    def test_entrypoint_reraises_transient_errors(self, db_session, test_engine, ingest):
        inst = make_instance(db_session)
        session_factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
        connector = PagedConnector([[doc("ALPHA/1")]], crash_on_page=0)

        with (
            patch("app.connectors.framework.fetch.SessionLocal", session_factory),
            patch("app.connectors.framework.fetch.build_connector", return_value=connector),
        ):
            with pytest.raises(RuntimeError, match="provider timeout"):
                run_connector_sync(inst.id)
