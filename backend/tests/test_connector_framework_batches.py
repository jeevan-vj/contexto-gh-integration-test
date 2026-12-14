"""CF-2: staged batches, index task, atomic finalize, backpressure, retry exhaustion."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import func, select

from app.connectors.framework import attempts
from app.connectors.framework.batches import StagedBatchDispatcher, abandon_batch, process_batch
from app.connectors.framework.fetch import run_attempt
from app.connectors.framework.interfaces import SlimConnector
from app.connectors.framework.models import SlimDocument
from app.models.db import ConnectorDocBatch, ConnectorSyncError, ConnectorSyncItem, SyncLog
from tests.connector_framework_helpers import PagedConnector, doc, make_instance

NOW = datetime(2026, 12, 1, 12, 0, 0)


@pytest.fixture
def ingest():
    with patch("app.connectors.framework.index.ingest_text_content", return_value=1) as mock:
        yield mock


def _batches(db_session, attempt_id: int) -> list[ConnectorDocBatch]:
    db_session.expire_all()
    return list(
        db_session.scalars(
            select(ConnectorDocBatch).where(ConnectorDocBatch.sync_log_id == attempt_id).order_by(ConnectorDocBatch.batch_num)
        ).all()
    )


def _log(db_session, attempt_id: int) -> SyncLog:
    db_session.expire_all()
    return db_session.get(SyncLog, attempt_id)


async def _stage_all(db_session, inst, connector, *, batch_size: int = 2) -> tuple[SyncLog, list[int]]:
    queued: list[int] = []
    attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
    status = await run_attempt(
        db_session,
        attempt.id,
        connector=connector,
        batch_size=batch_size,
        dispatcher=StagedBatchDispatcher(queued.append, max_pending=10, poll_seconds=0.01),
    )
    assert status == "running"
    return attempt, queued


class SlimPaged(PagedConnector, SlimConnector):
    slim_source_types = frozenset({"jira_issue"})

    def __init__(self, pages, listed: list[str]) -> None:
        super().__init__(pages)
        self.listed = listed

    async def list_slim_documents(self) -> AsyncIterator[list[SlimDocument]]:
        yield [SlimDocument(source_name=name, source_type="jira_issue") for name in self.listed]


class TestStagedDispatch:
    async def test_batches_are_stored_and_enqueued_without_indexing(self, db_session, ingest):
        inst = make_instance(db_session, tenant_id=5)
        connector = PagedConnector([[doc("ALPHA/1"), doc("ALPHA/2")], [doc("ALPHA/3")]])

        attempt, queued = await _stage_all(db_session, inst, connector)

        batches = _batches(db_session, attempt.id)
        assert [b.batch_num for b in batches] == [1, 2]
        assert queued == [b.id for b in batches]
        assert all(b.tenant_id == 5 and b.connector_instance_id == inst.id for b in batches)
        payload = json.loads(batches[0].payload_json)
        assert [d["source_name"] for d in payload] == ["ALPHA/1", "ALPHA/2"]
        assert all("tenant_id" not in d and "project_id" not in d for d in payload)
        ingest.assert_not_called()
        log = _log(db_session, attempt.id)
        assert log.status == "running"
        assert log.fetch_completed_at is not None
        assert (log.batches_queued, log.batches_done, log.docs_fetched) == (2, 0, 3)

    async def test_last_index_task_finalizes_the_attempt(self, db_session, ingest):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1"), doc("ALPHA/2")], [doc("ALPHA/3")]])
        attempt, queued = await _stage_all(db_session, inst, connector)
        attempts.stage_pending_cursor(db_session, attempt.id, '{"last_synced_at": "2026-12-01T11:00:00+00:00"}')

        first = await process_batch(db_session, queued[0])
        assert first == {"status": "indexed", "indexed": 2, "finalized": None}
        assert _log(db_session, attempt.id).status == "running"

        second = await process_batch(db_session, queued[1])

        assert second["finalized"] == "completed"
        log = _log(db_session, attempt.id)
        assert log.status == "completed"
        assert log.items_synced == 3
        assert _batches(db_session, attempt.id) == []
        db_session.refresh(inst)
        assert inst.sync_cursor == '{"last_synced_at": "2026-12-01T11:00:00+00:00"}'

    async def test_index_failures_are_recorded_against_the_attempt(self, db_session):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1"), doc("ALPHA/2")]])
        attempt, queued = await _stage_all(db_session, inst, connector)

        def flaky(**kwargs):
            if kwargs["source_name"] == "ALPHA/1":
                raise ValueError("rejected")
            return 1

        with patch("app.connectors.framework.index.ingest_text_content", side_effect=flaky):
            result = await process_batch(db_session, queued[0])

        assert result["finalized"] == "completed_with_errors"
        assert _log(db_session, attempt.id).failure_count == 1

    async def test_missing_batch_is_a_noop(self, db_session, ingest):
        assert await process_batch(db_session, 424242) == {"status": "missing"}
        ingest.assert_not_called()

    async def test_tenant_mismatch_is_rejected_and_audited(self, db_session, ingest):
        inst = make_instance(db_session, tenant_id=5)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.mark_batch_queued(db_session, attempt.id)
        batch = ConnectorDocBatch(
            sync_log_id=attempt.id,
            connector_instance_id=inst.id,
            tenant_id=999,
            batch_num=1,
            payload_json=json.dumps([doc("ALPHA/1").model_dump(mode="json")]),
        )
        db_session.add(batch)
        db_session.commit()

        result = await process_batch(db_session, batch.id)

        assert result == {"status": "rejected", "reason": "tenant mismatch"}
        ingest.assert_not_called()
        assert _batches(db_session, attempt.id) == []
        error = db_session.scalar(select(ConnectorSyncError).where(ConnectorSyncError.sync_log_id == attempt.id))
        assert "tenant mismatch" in error.message
        assert error.tenant_id == 5

    async def test_batches_of_a_failed_attempt_are_still_indexed(self, db_session, ingest):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1")]])
        attempt, queued = await _stage_all(db_session, inst, connector)
        attempts.fail_attempt(db_session, attempt.id, error="fetch crashed later", permanent=False)

        result = await process_batch(db_session, queued[0])

        assert result == {"status": "indexed", "indexed": 1, "finalized": None}
        ingest.assert_called_once()
        assert _log(db_session, attempt.id).status == "failed"
        names = db_session.scalars(select(ConnectorSyncItem.source_name)).all()
        assert names == ["ALPHA/1"]

    async def test_index_task_prunes_after_finalize_when_due(self, db_session, ingest):
        inst = make_instance(db_session)
        db_session.add(
            ConnectorSyncItem(
                connector_instance_id=inst.id,
                source_name="ALPHA/gone",
                source_type="jira_issue",
                content_hash="h",
                last_seen_at=NOW - timedelta(days=3),
            )
        )
        db_session.commit()
        connector = SlimPaged([[doc("ALPHA/1")]], listed=["ALPHA/1"])
        attempt, queued = await _stage_all(db_session, inst, connector)
        delete_chunks = MagicMock(return_value=1)

        with patch("app.connectors.framework.prune.delete_chunks_by_source", delete_chunks):
            await process_batch(db_session, queued[0], connector_factory=lambda instance: connector)

        assert [call.kwargs["source_name"] for call in delete_chunks.call_args_list] == ["ALPHA/gone"]


class TestRetryExhaustion:
    async def test_abandoned_batch_fails_attempt_and_discards_checkpoint(self, db_session, ingest):
        inst = make_instance(db_session)
        inst.sync_cursor = '{"last_synced_at": "2026-11-01T00:00:00+00:00"}'
        db_session.commit()
        connector = PagedConnector([[doc("ALPHA/1")], [doc("ALPHA/2")]])
        attempt, queued = await _stage_all(db_session, inst, connector, batch_size=1)
        attempts.stage_pending_cursor(db_session, attempt.id, '{"last_synced_at": "2026-12-01T11:00:00+00:00"}')

        abandon_batch(db_session, queued[0], error="embeddings down")

        log = _log(db_session, attempt.id)
        assert log.status == "failed"
        assert log.checkpoint_json is None
        assert "embeddings down" in log.error_message
        db_session.refresh(inst)
        assert inst.sync_cursor == '{"last_synced_at": "2026-11-01T00:00:00+00:00"}'
        assert db_session.scalar(select(func.count()).select_from(ConnectorDocBatch).where(ConnectorDocBatch.id == queued[0])) == 0

        retry = attempts.start_attempt(db_session, inst.id, now=NOW + timedelta(hours=1))
        assert retry.checkpoint_json is None

    async def test_remaining_batches_of_an_abandoned_attempt_do_not_finalize(self, db_session, ingest):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1")], [doc("ALPHA/2")]])
        attempt, queued = await _stage_all(db_session, inst, connector, batch_size=1)
        abandon_batch(db_session, queued[0], error="embeddings down")

        result = await process_batch(db_session, queued[1])

        assert result["finalized"] is None
        assert _log(db_session, attempt.id).status == "failed"


class TestBackpressure:
    async def test_fetch_waits_while_too_many_batches_are_pending(self, db_session, ingest):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1")], [doc("ALPHA/2")], [doc("ALPHA/3")]])
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        queued: list[int] = []
        dispatcher = StagedBatchDispatcher(queued.append, max_pending=1, poll_seconds=0.01)

        fetch = asyncio.create_task(
            run_attempt(db_session, attempt.id, connector=connector, batch_size=1, dispatcher=dispatcher)
        )
        for expected in (1, 2, 3):
            for _ in range(200):
                await asyncio.sleep(0.01)
                if len(queued) == expected:
                    break
            await asyncio.sleep(0.05)
            assert len(queued) == expected
            await process_batch(db_session, queued[-1])

        assert await fetch in ("running", "completed")
        assert _log(db_session, attempt.id).status == "completed"
        assert _log(db_session, attempt.id).items_synced == 3

    async def test_fetch_stops_when_attempt_is_no_longer_running(self, db_session, ingest):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1")], [doc("ALPHA/2")]])
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        queued: list[int] = []
        dispatcher = StagedBatchDispatcher(queued.append, max_pending=1, poll_seconds=0.01)

        fetch = asyncio.create_task(
            run_attempt(db_session, attempt.id, connector=connector, batch_size=1, dispatcher=dispatcher)
        )
        for _ in range(200):
            await asyncio.sleep(0.01)
            if queued:
                break
        abandon_batch(db_session, queued[0], error="embeddings down")

        with pytest.raises(RuntimeError, match="no longer running"):
            await fetch
        assert len(queued) == 1

    async def test_fetch_fails_resumably_when_index_queue_stalls(self, db_session, ingest):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1")], [doc("ALPHA/2")]])
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        queued: list[int] = []
        dispatcher = StagedBatchDispatcher(queued.append, max_pending=1, poll_seconds=0.01, stall_seconds=0.05)

        with pytest.raises(RuntimeError, match="index queue stalled"):
            await run_attempt(db_session, attempt.id, connector=connector, batch_size=1, dispatcher=dispatcher)

        log = _log(db_session, attempt.id)
        assert log.status == "failed"
        assert log.checkpoint_json is not None
        result = await process_batch(db_session, queued[0])
        assert result == {"status": "indexed", "indexed": 1, "finalized": None}
        retry = attempts.start_attempt(db_session, inst.id, now=NOW + timedelta(minutes=5))
        assert retry.checkpoint_json == log.checkpoint_json

    async def test_stall_timer_resets_when_batches_complete(self, db_session, ingest):
        inst = make_instance(db_session)
        connector = PagedConnector([[doc("ALPHA/1")], [doc("ALPHA/2")], [doc("ALPHA/3")]])
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        queued: list[int] = []
        dispatcher = StagedBatchDispatcher(queued.append, max_pending=1, poll_seconds=0.01, stall_seconds=0.15)

        fetch = asyncio.create_task(
            run_attempt(db_session, attempt.id, connector=connector, batch_size=1, dispatcher=dispatcher)
        )
        for expected in (1, 2, 3):
            for _ in range(200):
                await asyncio.sleep(0.01)
                if len(queued) == expected:
                    break
            await asyncio.sleep(0.1)
            await process_batch(db_session, queued[-1])

        assert await fetch in ("running", "completed")
        assert _log(db_session, attempt.id).status == "completed"
