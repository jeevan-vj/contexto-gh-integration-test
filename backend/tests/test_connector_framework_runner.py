"""CF-1: ConnectorRunner contract (batching, failures, single final checkpoint)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime

import pytest

from app.connectors.framework.interfaces import CheckpointedConnector, ConnectorItem
from app.connectors.framework.models import CheckpointDone, ConnectorCheckpoint, ConnectorFailure, DocumentBatch
from app.connectors.framework.runner import ConnectorRunner
from tests.connector_framework_helpers import PagedConnector, doc

END = datetime(2026, 12, 1, 12, 0, 0)


async def _collect(runner: ConnectorRunner, checkpoint: ConnectorCheckpoint) -> list:
    return [item async for item in runner.run(None, END, checkpoint)]


class ScriptedConnector(CheckpointedConnector[ConnectorCheckpoint]):
    checkpoint_model = ConnectorCheckpoint

    def __init__(self, items: list) -> None:
        super().__init__()
        self.items = items

    async def load_from_checkpoint(
        self, start: datetime | None, end: datetime, checkpoint: ConnectorCheckpoint
    ) -> AsyncIterator[ConnectorItem]:
        for item in self.items:
            yield item


class TestConnectorRunner:
    async def test_batches_documents_and_flushes_before_checkpoint(self):
        connector = PagedConnector([[doc("A/1"), doc("A/2"), doc("A/3"), doc("A/4"), doc("A/5")]])
        runner = ConnectorRunner(connector, batch_size=2)

        items = await _collect(runner, connector.build_dummy_checkpoint())

        batches = [item for item in items if isinstance(item, DocumentBatch)]
        assert [len(batch.documents) for batch in batches] == [2, 2, 1]
        assert isinstance(items[-1], CheckpointDone)
        assert items[-1].checkpoint.page == 1
        assert items[-1].checkpoint.has_more is False

    async def test_failures_pass_through_in_order(self):
        failure = ConnectorFailure(source_name="A/2", message="comment fetch failed")
        connector = PagedConnector([[doc("A/1"), failure, doc("A/3")]])
        runner = ConnectorRunner(connector, batch_size=10)

        items = await _collect(runner, connector.build_dummy_checkpoint())

        assert items[0] == failure
        assert [d.source_name for d in items[1].documents] == ["A/1", "A/3"]
        assert isinstance(items[2], CheckpointDone)

    async def test_missing_checkpoint_raises(self):
        runner = ConnectorRunner(ScriptedConnector([doc("A/1")]), batch_size=10)

        with pytest.raises(RuntimeError, match="without a checkpoint"):
            await _collect(runner, ConnectorCheckpoint())

    async def test_item_after_checkpoint_raises(self):
        connector = ScriptedConnector([CheckpointDone(ConnectorCheckpoint(has_more=False)), doc("A/1")])
        runner = ConnectorRunner(connector, batch_size=10)

        with pytest.raises(RuntimeError, match="after its checkpoint"):
            await _collect(runner, ConnectorCheckpoint())

    async def test_unknown_item_type_raises(self):
        runner = ConnectorRunner(ScriptedConnector(["not a document"]), batch_size=10)

        with pytest.raises(TypeError, match="Unsupported connector item"):
            await _collect(runner, ConnectorCheckpoint())
