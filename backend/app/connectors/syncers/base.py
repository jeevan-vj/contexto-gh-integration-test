from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.connectors.crypto import decrypt_auth_data
from app.ingestion.common import chunk_text, upsert_chunks
from app.logging import get_logger
from app.models.db import ConnectorInstance

logger = get_logger(__name__)

ProgressCallback = Callable[[str, int], None]


@dataclass
class SyncResult:
    items_synced: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass
class CheckpointState:
    """Optional checkpoint for resumable sync (Onyx-style)."""

    last_repo: str = ""
    last_source_type: str = ""
    has_more: bool = False


class BaseSyncer(ABC):
    def __init__(self, instance: ConnectorInstance, on_progress: ProgressCallback | None = None) -> None:
        self.instance = instance
        self.tenant_id = instance.tenant_id
        self.project_id = instance.project_id or 0
        self._auth_data: dict | None = None
        self._on_progress = on_progress

    def _report_progress(self, message: str, items_so_far: int = 0) -> None:
        if self._on_progress:
            self._on_progress(message, items_so_far)

    @property
    def auth_data(self) -> dict:
        if self._auth_data is None:
            self._auth_data = decrypt_auth_data(self.instance.auth_data_encrypted)
        return self._auth_data

    @property
    def token(self) -> str:
        return self.auth_data.get("access_token", "")

    @property
    def config(self) -> dict:
        return self.instance.config

    @abstractmethod
    async def sync(self) -> SyncResult:
        """Run a full sync of all configured data sources."""

    @abstractmethod
    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        """Handle a single webhook event."""

    async def _ingest_text(
        self,
        text: str,
        source_name: str,
        source_type: str,
        source_url: str = "",
        extra_metadata: dict | None = None,
    ) -> int:
        if not text or not text.strip():
            return 0

        chunks_raw = chunk_text(text)
        chunks = [{"text": t, "metadata": extra_metadata or {}} for t in chunks_raw]

        return await asyncio.to_thread(
            upsert_chunks,
            tenant_id=self.tenant_id,
            project_id=self.project_id,
            source_type=source_type,
            source_name=source_name,
            source_url=source_url,
            chunks=chunks,
        )
