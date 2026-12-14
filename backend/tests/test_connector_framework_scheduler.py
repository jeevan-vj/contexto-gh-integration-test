"""CF-3: should_sync, jitter, failure backoff, fenced dispatch, coordination backends."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

from app.connectors.framework.coordination import InMemoryCoordinator, RedisCoordinator
from app.connectors.framework.scheduler import (
    BACKOFF_BASE_SECONDS,
    dispatch_due_instances,
    jitter_seconds,
    retry_delay_seconds,
    should_sync,
)
from app.models.db import SyncLog
from tests.connector_framework_helpers import make_instance

NOW = datetime(2026, 12, 1, 12, 0, 0)
REFRESH = 6 * 3600


def _attempt(db, inst, *, status: str, started: datetime, completed: datetime | None = None, sync_type: str = "full"):
    log = SyncLog(
        connector_instance_id=inst.id,
        sync_type=sync_type,
        status=status,
        started_at=started,
        completed_at=completed if completed is not None else (None if status == "running" else started),
        items_synced=0,
    )
    db.add(log)
    db.commit()
    return log


class TestShouldSync:
    def test_never_synced_instance_is_due(self, db_session):
        inst = make_instance(db_session)
        assert should_sync(db_session, inst, now=NOW, default_refresh_seconds=REFRESH)

    @pytest.mark.parametrize("status", ["paused", "error", "disconnected"])
    def test_only_active_instances_are_scheduled(self, db_session, status):
        inst = make_instance(db_session, status=status)
        assert not should_sync(db_session, inst, now=NOW, default_refresh_seconds=REFRESH)

    @pytest.mark.parametrize("sync_type", ["full", "webhook"])
    def test_running_attempt_blocks_scheduling(self, db_session, sync_type):
        inst = make_instance(db_session)
        _attempt(db_session, inst, status="running", started=NOW - timedelta(minutes=5), sync_type=sync_type)
        assert not should_sync(db_session, inst, now=NOW, default_refresh_seconds=REFRESH)

    def test_waits_refresh_plus_jitter_after_success(self, db_session):
        inst = make_instance(db_session)
        inst.last_sync_at = NOW - timedelta(hours=1)
        db_session.commit()
        _attempt(db_session, inst, status="completed", started=NOW - timedelta(hours=1))
        due_at = inst.last_sync_at + timedelta(seconds=REFRESH + jitter_seconds(inst.id, REFRESH))

        assert not should_sync(db_session, inst, now=due_at - timedelta(seconds=1), default_refresh_seconds=REFRESH)
        assert should_sync(db_session, inst, now=due_at, default_refresh_seconds=REFRESH)

    def test_instance_refresh_overrides_default(self, db_session):
        inst = make_instance(db_session)
        inst.refresh_freq_seconds = 600
        inst.last_sync_at = NOW - timedelta(minutes=11)
        db_session.commit()
        _attempt(db_session, inst, status="completed", started=inst.last_sync_at)

        assert should_sync(db_session, inst, now=NOW, default_refresh_seconds=REFRESH)

    def test_failures_back_off_exponentially_capped_at_refresh(self, db_session):
        inst = make_instance(db_session)
        inst.last_sync_at = NOW - timedelta(days=2)
        db_session.commit()
        last_failure = NOW - timedelta(minutes=9)
        _attempt(db_session, inst, status="completed", started=NOW - timedelta(days=2))
        _attempt(db_session, inst, status="failed", started=NOW - timedelta(minutes=30))
        _attempt(db_session, inst, status="failed", started=NOW - timedelta(minutes=20))
        _attempt(db_session, inst, status="failed", started=last_failure)

        # three consecutive failures: 300 * 2^2 = 1200s
        assert not should_sync(db_session, inst, now=last_failure + timedelta(seconds=1199), default_refresh_seconds=REFRESH)
        assert should_sync(db_session, inst, now=last_failure + timedelta(seconds=1200), default_refresh_seconds=REFRESH)

    def test_canceled_attempt_is_not_restarted_before_refresh(self, db_session):
        inst = make_instance(db_session)
        inst.last_sync_at = NOW - timedelta(days=2)
        db_session.commit()
        _attempt(db_session, inst, status="completed", started=NOW - timedelta(days=2))
        canceled_at = NOW - timedelta(minutes=1)
        _attempt(db_session, inst, status="canceled", started=NOW - timedelta(minutes=10), completed=canceled_at)

        assert not should_sync(db_session, inst, now=NOW, default_refresh_seconds=REFRESH)
        later = canceled_at + timedelta(seconds=REFRESH + jitter_seconds(inst.id, REFRESH))
        assert should_sync(db_session, inst, now=later, default_refresh_seconds=REFRESH)

    def test_webhook_attempts_do_not_count_as_syncs(self, db_session):
        inst = make_instance(db_session)
        _attempt(db_session, inst, status="completed", started=NOW - timedelta(minutes=1), sync_type="webhook")

        assert should_sync(db_session, inst, now=NOW, default_refresh_seconds=REFRESH)


class TestBackoffAndJitter:
    def test_retry_delay_doubles_and_caps(self):
        assert retry_delay_seconds(1, REFRESH) == BACKOFF_BASE_SECONDS
        assert retry_delay_seconds(2, REFRESH) == BACKOFF_BASE_SECONDS * 2
        assert retry_delay_seconds(30, REFRESH) == REFRESH

    def test_jitter_is_deterministic_and_within_ten_percent(self):
        values = [jitter_seconds(instance_id, REFRESH) for instance_id in range(1, 200)]
        assert values == [jitter_seconds(instance_id, REFRESH) for instance_id in range(1, 200)]
        assert all(0 <= value <= REFRESH * 0.1 for value in values)
        assert len(set(values)) > 50


class TestDispatch:
    def test_dispatches_due_instances_oldest_first_up_to_limit(self, db_session):
        never = make_instance(db_session)
        old = make_instance(db_session)
        recent = make_instance(db_session)
        old.last_sync_at = NOW - timedelta(days=3)
        recent.last_sync_at = NOW - timedelta(days=1)
        db_session.commit()
        for inst in (old, recent):
            _attempt(db_session, inst, status="completed", started=inst.last_sync_at)
        enqueued: list[int] = []

        dispatched = dispatch_due_instances(
            db_session,
            coordinator=InMemoryCoordinator(),
            enqueue=enqueued.append,
            now=NOW,
            limit=2,
            default_refresh_seconds=REFRESH,
            fence_ttl_seconds=3600,
        )

        assert dispatched == enqueued == [never.id, old.id]

    def test_fence_prevents_queueing_an_instance_twice(self, db_session):
        inst = make_instance(db_session)
        coordinator = InMemoryCoordinator()
        enqueued: list[int] = []
        kwargs = dict(
            coordinator=coordinator,
            enqueue=enqueued.append,
            now=NOW,
            limit=10,
            default_refresh_seconds=REFRESH,
            fence_ttl_seconds=3600,
        )

        dispatch_due_instances(db_session, **kwargs)
        dispatch_due_instances(db_session, **kwargs)
        assert enqueued == [inst.id]

        coordinator.clear_fence(inst.id)
        dispatch_due_instances(db_session, **kwargs)
        assert enqueued == [inst.id, inst.id]

    def test_failed_enqueue_clears_the_fence(self, db_session):
        inst = make_instance(db_session)
        coordinator = InMemoryCoordinator()
        broken = MagicMock(side_effect=ConnectionError("broker down"))

        dispatched = dispatch_due_instances(
            db_session,
            coordinator=coordinator,
            enqueue=broken,
            now=NOW,
            limit=10,
            default_refresh_seconds=REFRESH,
            fence_ttl_seconds=3600,
        )

        assert dispatched == []
        assert coordinator.set_fence(inst.id, ttl_seconds=60)

    def test_limit_counts_only_dispatched_instances(self, db_session):
        paused = make_instance(db_session, status="paused")
        busy = make_instance(db_session)
        _attempt(db_session, busy, status="running", started=NOW - timedelta(minutes=1))
        due = make_instance(db_session)
        enqueued: list[int] = []

        dispatch_due_instances(
            db_session,
            coordinator=InMemoryCoordinator(),
            enqueue=enqueued.append,
            now=NOW,
            limit=1,
            default_refresh_seconds=REFRESH,
            fence_ttl_seconds=3600,
        )

        assert enqueued == [due.id]
        assert paused.id not in enqueued


class TestCoordinators:
    def test_in_memory_lock_and_fence_expire(self):
        clock = [100.0]
        coordinator = InMemoryCoordinator(clock=lambda: clock[0])

        assert coordinator.acquire_lock("beat", ttl_seconds=10)
        assert not coordinator.acquire_lock("beat", ttl_seconds=10)
        assert coordinator.set_fence(1, ttl_seconds=5)
        assert not coordinator.set_fence(1, ttl_seconds=5)
        clock[0] += 11
        assert coordinator.acquire_lock("beat", ttl_seconds=10)
        assert coordinator.set_fence(1, ttl_seconds=5)
        coordinator.release_lock("beat")
        assert coordinator.acquire_lock("beat", ttl_seconds=10)

    def test_redis_coordinator_uses_set_nx_with_expiry(self):
        client = MagicMock()
        client.set.return_value = True
        coordinator = RedisCoordinator(client)

        assert coordinator.set_fence(9, ttl_seconds=120)
        client.set.assert_called_with("contexto:connector_fence:sync:9", "1", nx=True, ex=120)
        coordinator.clear_fence(9)
        client.delete.assert_called_with("contexto:connector_fence:sync:9")
        coordinator.set_fence(9, ttl_seconds=60, kind="prune")
        client.set.assert_called_with("contexto:connector_fence:prune:9", "1", nx=True, ex=60)

    def test_redis_lock_release_only_deletes_own_token(self):
        client = MagicMock()
        client.set.return_value = True
        coordinator = RedisCoordinator(client)

        assert coordinator.acquire_lock("beat", ttl_seconds=55)
        token = client.set.call_args.args[1]
        coordinator.release_lock("beat")

        script_args = client.eval.call_args.args
        assert script_args[1:] == (1, "contexto:lock:beat", token)
