"""CF-2: Celery wiring for staged indexing (task routes, enqueue path, retry exhaustion)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.background.tasks import connector_index, connector_sync
from app.celery_app import app as celery_app


class TestQueues:
    def test_index_task_routes_to_connector_index(self):
        routes = celery_app.conf.task_routes
        assert routes["app.background.tasks.connector_index.index_connector_batch"] == {"queue": "connector_index"}

    def test_default_workers_consume_every_connector_queue(self):
        names = {queue.name for queue in celery_app.conf.task_queues}
        assert {"celery", "connector_index"} <= names


class TestSyncTaskEnqueuesBatches:
    def test_celery_sync_stages_batches_for_the_index_queue(self):
        settings = SimpleNamespace(use_celery=True)
        with (
            patch.object(connector_sync, "get_settings", return_value=settings),
            patch.object(connector_sync, "run_connector_sync", return_value={"status": "running"}) as run,
        ):
            connector_sync.sync_connector_instance.run(7)

        assert run.call_args.args == (7,)
        assert run.call_args.kwargs["enqueue_batch"] == connector_index.enqueue_index_batch

    def test_without_celery_the_sync_indexes_inline(self):
        settings = SimpleNamespace(use_celery=False)
        with (
            patch.object(connector_sync, "get_settings", return_value=settings),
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
