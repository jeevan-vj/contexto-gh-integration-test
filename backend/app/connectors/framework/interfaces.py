"""Connector contracts (ADR-0005).

A ``CheckpointedConnector`` serves one slice of work per ``load_from_checkpoint`` call:
documents and failures, then exactly one ``CheckpointDone``. The fetch loop persists that
checkpoint and calls again while ``checkpoint.has_more`` is true, so a crash resumes from
the last saved checkpoint instead of from the start.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import ClassVar, Generic, TypeVar

from app.connectors.framework.models import (
    CheckpointDone,
    ConnectorCheckpoint,
    ConnectorDocument,
    ConnectorFailure,
    SlimDocument,
)

CT = TypeVar("CT", bound=ConnectorCheckpoint)

ConnectorItem = ConnectorDocument | ConnectorFailure | CheckpointDone
ProgressReporter = Callable[[str], None]

PROGRESS_THROTTLE_SECONDS = 3.0


class CheckpointedConnector(ABC, Generic[CT]):
    checkpoint_model: ClassVar[type[ConnectorCheckpoint]] = ConnectorCheckpoint
    # Legacy syncers report per-scope errors as strings; only native connectors fail on volume.
    enforce_failure_threshold: ClassVar[bool] = True

    def __init__(self) -> None:
        # entity_id -> earliest window start of unresolved failures (None means full listing).
        self.entity_backfill: dict[str, datetime | None] = {}
        # Cursor payload applied to the instance only when the attempt completes.
        self.pending_cursor: str | None = None
        self.progress: ProgressReporter | None = None
        self._last_progress_at = 0.0

    def build_dummy_checkpoint(self) -> CT:
        return self.checkpoint_model()  # type: ignore[return-value]

    def validate_checkpoint_json(self, raw: str) -> CT:
        return self.checkpoint_model.model_validate_json(raw)  # type: ignore[return-value]

    def report_progress(self, message: str, *, force: bool = False) -> None:
        if self.progress is None:
            return
        now = time.monotonic()
        if not force and now - self._last_progress_at < PROGRESS_THROTTLE_SECONDS:
            return
        self._last_progress_at = now
        self.progress(message)

    @abstractmethod
    def load_from_checkpoint(self, start: datetime | None, end: datetime, checkpoint: CT) -> AsyncIterator[ConnectorItem]:
        """Yield documents and failures for one slice, then a single ``CheckpointDone``."""


class SlimConnector(ABC):
    """Lists every live source name cheaply so pruning can delete what the provider removed."""

    slim_source_types: ClassVar[frozenset[str]]

    @abstractmethod
    def list_slim_documents(self) -> AsyncIterator[list[SlimDocument]]:
        """Yield batches covering every configured scope. Raise if any scope cannot be listed."""

    async def confirm_missing(self, candidates: list[SlimDocument]) -> set[str]:
        """Return the source names among ``candidates`` that are really gone.

        Offset-paged listings can skip a live item when another item is deleted mid-listing.
        Override to look each candidate up; return only names the provider confirms deleted.
        """
        return {candidate.source_name for candidate in candidates}
