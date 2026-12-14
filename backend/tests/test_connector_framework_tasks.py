"""CF-2: Celery wiring for staged indexing (task routes, enqueue path, retry exhaustion)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.background.tasks import connector_index, connector_prune, connector_sync
from app.celery_app import app as celery_app


class TestQueues:
    def test_index_task_routes_to_connector_index(self):
        routes = celery_app.conf.task_routes
        assert routes["app.background.tasks.connector_index.index_connector_batch"] == {"queue": "connector_index"}

    def test_default_workers_consume_every_connector_queue(self):
        names = {queue.name for queue in celery_app.conf.task_queues}
        assert {"celery", "connector_fetch", "connector_index", "connector_webhook", "connector_prune"} <= names

    def test_sync_and_webhook_tasks_route_to_their_queues(self):
        routes = celery_app.conf.task_routes
        assert routes["app.background.tasks.connector_sync.sync_connector_instance"] == {"queue": "connector_fetch"}
        assert routes["app.background.tasks.connector_sync.sync_connector_incremental"] == {"queue": "connector_webhook"}

    def test_beat_checks_for_connector_runs_every_minute(self):
        entry = celery_app.conf.beat_schedule["check_for_connector_runs"]
        assert entry["task"] == "app.background.tasks.connector_sync.check_for_connector_runs"
        assert entry["schedule"] == 60.0
        assert "sync_connectors_periodic" not in celery_app.conf.beat_schedule


class TestPruneTasks:
    def test_prune_task_routes_to_connector_prune(self):
        routes = celery_app.conf.task_routes
        assert routes["app.background.tasks.connector_prune.prune_connector_instance"] == {"queue": "connector_prune"}

    def test_beat_checks_for_pruning_every_five_minutes(self):
        entry = celery_app.conf.beat_schedule["check_for_pruning"]
        assert entry["task"] == "app.background.tasks.connector_prune.check_for_pruning"
        assert entry["schedule"] == 300.0

    def test_check_skips_when_locked(self):
        coordinator = MagicMock()
        coordinator.acquire_lock.return_value = False
        with (
            patch.object(connector_prune, "get_coordinator", return_value=coordinator),
            patch.object(connector_prune, "dispatch_due_prunes") as dispatch,
        ):
            assert connector_prune.check_for_pruning.run() == {"status": "locked"}
        dispatch.assert_not_called()

    def test_check_dispatches_and_releases_the_lock(self):
        coordinator = MagicMock()
        coordinator.acquire_lock.return_value = True
        settings = SimpleNamespace(connector_max_dispatch_per_tick=25, connector_fence_ttl_seconds=3600)
        with (
            patch.object(connector_prune, "get_settings", return_value=settings),
            patch.object(connector_prune, "get_coordinator", return_value=coordinator),
            patch.object(connector_prune, "SessionLocal"),
            patch.object(connector_prune, "dispatch_due_prunes", return_value=[5]) as dispatch,
        ):
            result = connector_prune.check_for_pruning.run()

        assert result == {"status": "dispatched", "count": 1}
        assert dispatch.call_args.kwargs["enqueue"] == connector_prune.enqueue_prune
        coordinator.release_lock.assert_called_once()

    def test_prune_task_clears_its_fence_even_on_error(self):
        coordinator = MagicMock()
        with (
            patch.object(connector_prune, "get_coordinator", return_value=coordinator),
            patch.object(connector_prune, "_prune", side_effect=RuntimeError("db down")),
            pytest.raises(RuntimeError),
        ):
            connector_prune.prune_connector_instance.run(8)

        coordinator.clear_fence.assert_called_once_with(8, kind="prune")

    def test_prune_task_returns_the_result(self):
        with (
            patch.object(connector_prune, "get_coordinator"),
            patch.object(connector_prune, "_prune", return_value={"status": "completed"}) as prune,
        ):
            assert connector_prune.prune_connector_instance.run(8) == {"status": "completed"}
        prune.assert_called_once_with(8)


class TestSchedulerTask:
    def test_skips_when_another_beat_holds_the_lock(self):
        coordinator = MagicMock()
        coordinator.acquire_lock.return_value = False
        settings = SimpleNamespace(sync_scheduled_enabled=True)
        with (
            patch.object(connector_sync, "get_settings", return_value=settings),
            patch.object(connector_sync, "get_coordinator", return_value=coordinator),
            patch.object(connector_sync, "dispatch_due_instances") as dispatch,
        ):
            result = connector_sync.check_for_connector_runs.run()

        assert result == {"status": "locked"}
        dispatch.assert_not_called()

    def test_dispatches_under_the_lock_and_releases_it(self):
        coordinator = MagicMock()
        coordinator.acquire_lock.return_value = True
        settings = SimpleNamespace(
            sync_scheduled_enabled=True,
            sync_interval_hours=6,
            connector_max_dispatch_per_tick=25,
            connector_fence_ttl_seconds=3600,
        )
        with (
            patch.object(connector_sync, "get_settings", return_value=settings),
            patch.object(connector_sync, "get_coordinator", return_value=coordinator),
            patch.object(connector_sync, "SessionLocal"),
            patch.object(connector_sync, "dispatch_due_instances", return_value=[3, 4]) as dispatch,
        ):
            result = connector_sync.check_for_connector_runs.run()

        assert result == {"status": "dispatched", "count": 2}
        kwargs = dispatch.call_args.kwargs
        assert kwargs["limit"] == 25
        assert kwargs["default_refresh_seconds"] == 6 * 3600
        assert kwargs["fence_ttl_seconds"] == 3600
        assert kwargs["enqueue"] == connector_sync.enqueue_sync
        coordinator.release_lock.assert_called_once()

    def test_disabled_schedule_does_nothing(self):
        settings = SimpleNamespace(sync_scheduled_enabled=False)
        with patch.object(connector_sync, "get_settings", return_value=settings):
            assert connector_sync.check_for_connector_runs.run() == {"status": "disabled"}

    def test_legacy_periodic_task_delegates(self):
        with patch.object(connector_sync, "check_for_connector_runs") as task:
            task.run.return_value = {"status": "locked"}
            assert connector_sync.check_and_sync_connectors.run() == {"status": "locked"}

    def test_finished_sync_clears_the_fence(self):
        coordinator = MagicMock()
        settings = SimpleNamespace(use_celery=False)
        with (
            patch.object(connector_sync, "get_settings", return_value=settings),
            patch.object(connector_sync, "get_coordinator", return_value=coordinator),
            patch.object(connector_sync, "run_connector_sync", return_value={"status": "canceled"}),
        ):
            connector_sync.sync_connector_instance.run(7)

        coordinator.clear_fence.assert_called_once_with(7)

    def test_retrying_sync_keeps_the_fence(self):
        coordinator = MagicMock()
        settings = SimpleNamespace(use_celery=False)
        with (
            patch.object(connector_sync, "get_settings", return_value=settings),
            patch.object(connector_sync, "get_coordinator", return_value=coordinator),
            patch.object(connector_sync, "run_connector_sync", side_effect=ConnectionError("provider down")),
            pytest.raises(ConnectionError),
        ):
            connector_sync.sync_connector_instance.run(7)

        coordinator.clear_fence.assert_not_called()


class TestSyncTaskEnqueuesBatches:
    def test_celery_sync_stages_batches_for_the_index_queue(self):
        settings = SimpleNamespace(use_celery=True)
        with (
            patch.object(connector_sync, "get_settings", return_value=settings),
            patch.object(connector_sync, "get_coordinator"),
            patch.object(connector_sync, "run_connector_sync", return_value={"status": "running"}) as run,
        ):
            connector_sync.sync_connector_instance.run(7)

        assert run.call_args.args == (7,)
        assert run.call_args.kwargs["enqueue_batch"] == connector_index.enqueue_index_batch

    def test_without_celery_the_sync_indexes_inline(self):
        settings = SimpleNamespace(use_celery=False)
        with (
            patch.object(connector_sync, "get_settings", return_value=settings),
            patch.object(connector_sync, "get_coordinator"),
            patch.object(connector_sync, "run_connector_sync", return_value={"status": "completed"}) as run,
        ):
            connector_sync.sync_connector_instance.run(7)

        assert run.call_args.kwargs["enqueue_batch"] is None


class TestIndexTask:
    def test_enqueue_uses_the_index_task(self):
        with patch.object(connector_index.index_connector_batch, "delay") as delay:
            connector_index.enqueue_index_batch(11)

        delay.assert_called_once_with(11)

    def test_success_returns_process_result(self):
        with patch.object(connector_index, "_process", return_value={"status": "indexed"}) as process:
            result = connector_index.index_connector_batch.run(11)

        process.assert_called_once_with(11)
        assert result == {"status": "indexed"}

    def test_exhausted_retries_abandon_the_batch(self):
        abandon = MagicMock()
        task = connector_index.index_connector_batch
        with (
            patch.object(connector_index, "_process", side_effect=ConnectionError("embeddings down")),
            patch.object(connector_index, "_abandon", abandon),
            patch.object(task, "max_retries", 0),
        ):
            result = task.run(11)

        abandon.assert_called_once()
        assert abandon.call_args.args[0] == 11
        assert "embeddings down" in abandon.call_args.kwargs["error"]
        assert result == {"status": "abandoned", "batch_id": 11}
