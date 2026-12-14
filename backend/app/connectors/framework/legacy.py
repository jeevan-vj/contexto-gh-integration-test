"""Runs an existing ``BaseSyncer`` behind the ``CheckpointedConnector`` contract (ADR-0005).

The syncer runs as a task. Its ``_ingest_text`` / ``_ingest_if_changed`` calls push documents
into a bounded queue instead of embedding inline, and its cursor writes are staged on the
attempt instead of written to the instance. Syncers that expose ``checkpoint_units()`` (GitHub
repos) get one checkpoint per unit, so a crash resumes at the unit that failed.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Awaitable
from datetime import datetime

from app.connectors.framework.interfaces import CheckpointedConnector, ConnectorItem
from app.connectors.framework.models import CheckpointDone, ConnectorCheckpoint, ConnectorDocument, ConnectorFailure
from app.connectors.syncers.base import BaseSyncer, SyncResult

QUEUE_SIZE = 64

_DONE = object()


class LegacyCheckpoint(ConnectorCheckpoint):
    # None until the first call resolves the syncer's units.
    units_remaining: list[str] | None = None


class LegacySyncerConnector(CheckpointedConnector[LegacyCheckpoint]):
    checkpoint_model = LegacyCheckpoint
    enforce_failure_threshold = False

    def __init__(self, syncer: BaseSyncer) -> None:
        super().__init__()
        self.syncer = syncer
        self._queue: asyncio.Queue | None = None
        syncer.attach_framework_sinks(documents=self._emit_document, cursor=self._stage_cursor)
        syncer._on_progress = self._forward_progress

    async def _emit_document(self, document: ConnectorDocument) -> None:
        if self._queue is None:
            raise RuntimeError("Legacy syncer emitted a document outside load_from_checkpoint")
        await self._queue.put(document)

    def _stage_cursor(self, payload: str) -> None:
        self.pending_cursor = payload

    def _forward_progress(self, message: str, items_so_far: int) -> None:
        self.report_progress(message)

    async def load_from_checkpoint(
        self, start: datetime | None, end: datetime, checkpoint: LegacyCheckpoint
    ) -> AsyncIterator[ConnectorItem]:
        units = checkpoint.units_remaining
        if units is None:
            units = self.syncer.checkpoint_units()

        if not units:
            async for item in self._drain(self.syncer.sync()):
                yield item
            yield CheckpointDone(LegacyCheckpoint(has_more=False, units_remaining=[]))
            return

        unit, remaining = units[0], list(units[1:])
        self.report_progress(f"Syncing {unit}...", force=True)
        async for item in self._drain(self.syncer.sync_unit(unit)):
            yield item
        yield CheckpointDone(LegacyCheckpoint(has_more=bool(remaining), units_remaining=remaining))

    async def _drain(self, work: Awaitable[SyncResult]) -> AsyncIterator[ConnectorItem]:
        queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._queue = queue

        async def run() -> SyncResult:
            try:
                return await work
            finally:
                # When the consumer closed the slice the queue may be full and nobody reads it.
                if not asyncio.current_task().cancelling():
                    await queue.put(_DONE)

        task = asyncio.create_task(run())
        try:
            while True:
                item = await queue.get()
                if item is _DONE:
                    break
                yield item
            result = await task
        finally:
            self._queue = None
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

        for error in result.errors:
            yield ConnectorFailure(message=str(error)[:1024])
