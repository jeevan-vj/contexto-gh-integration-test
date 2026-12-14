"""Batches connector output and enforces the single-final-checkpoint contract."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import datetime

from app.connectors.framework.interfaces import CheckpointedConnector
from app.connectors.framework.models import (
    CheckpointDone,
    ConnectorCheckpoint,
    ConnectorDocument,
    ConnectorFailure,
    DocumentBatch,
)

DEFAULT_BATCH_SIZE = 16

RunnerItem = DocumentBatch | ConnectorFailure | CheckpointDone


class ConnectorRunner:
    def __init__(self, connector: CheckpointedConnector, batch_size: int = DEFAULT_BATCH_SIZE) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        self.connector = connector
        self.batch_size = batch_size

    async def run(
        self, start: datetime | None, end: datetime, checkpoint: ConnectorCheckpoint
    ) -> AsyncIterator[RunnerItem]:
        pending: list[ConnectorDocument] = []
        done: CheckpointDone | None = None
        async with aclosing(self.connector.load_from_checkpoint(start, end, checkpoint)) as items:
            async for item in items:
                if done is not None:
                    raise RuntimeError("Connector yielded an item after its checkpoint")
                if isinstance(item, ConnectorDocument):
                    pending.append(item)
                    if len(pending) >= self.batch_size:
                        yield DocumentBatch(pending)
                        pending = []
                elif isinstance(item, ConnectorFailure):
                    yield item
                elif isinstance(item, CheckpointDone):
                    done = item
                else:
                    raise TypeError(f"Unsupported connector item: {type(item).__name__}")
        if pending:
            yield DocumentBatch(pending)
        if done is None:
            raise RuntimeError("Connector finished without a checkpoint")
        yield done
