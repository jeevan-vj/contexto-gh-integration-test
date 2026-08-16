from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.connectors.delta import (
    compute_hash,
    get_cursor,
    get_item_hash,
    list_unseen,
    purge_item,
    record_item,
    save_cursor,
    touch_item,
)
from app.connectors.crypto import decrypt_auth_data
from app.ingestion.text import ingest_text_content
from app.logging import get_logger
from app.models.db import ConnectorInstance
from app.vectordb.delete import delete_chunks_by_source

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
        source_updated_at: datetime | None = None,
    ) -> int:
        if not text or not text.strip():
            return 0

        metadata = dict(extra_metadata or {})
        metadata.setdefault("provider", self.instance.connector_id)
        metadata.setdefault("connector_instance_id", self.instance.id)

        return await asyncio.to_thread(
            ingest_text_content,
            tenant_id=self.tenant_id,
            project_id=self.project_id,
            source_name=source_name,
            text=text,
            source_type=source_type,
            source_url=source_url,
            extra_metadata=metadata,
            source_updated_at=source_updated_at,
        )

    def _get_delta_cursor(self) -> datetime | None:
        return get_cursor(self.instance)

    async def _save_delta_cursor(self, cursor_dt: datetime) -> None:
        await asyncio.to_thread(save_cursor, self.instance.id, cursor_dt)

    async def _ingest_if_changed(
        self,
        *,
        source_name: str,
        source_type: str,
        text: str,
        source_url: str = "",
        extra_metadata: dict | None = None,
        external_updated_at: datetime | None = None,
        seen_at: datetime | None = None,
    ) -> int:
        if not text or not text.strip():
            return 0

        current_hash = compute_hash(text)
        existing_hash = await asyncio.to_thread(
            get_item_hash,
            connector_instance_id=self.instance.id,
            source_name=source_name,
            source_type=source_type,
        )
        if existing_hash == current_hash:
            await asyncio.to_thread(
                touch_item,
                connector_instance_id=self.instance.id,
                source_name=source_name,
                source_type=source_type,
                seen_at=seen_at,
                external_updated_at=external_updated_at,
            )
            return 0

        indexed = await self._ingest_text(
            text=text,
            source_name=source_name,
            source_type=source_type,
            source_url=source_url,
            extra_metadata=extra_metadata,
            source_updated_at=external_updated_at,
        )
        await asyncio.to_thread(
            record_item,
            connector_instance_id=self.instance.id,
            source_name=source_name,
            source_type=source_type,
            content_hash=current_hash,
            external_updated_at=external_updated_at,
            seen_at=seen_at,
        )
        return indexed

    async def _reconcile_deletes(self, *, run_started_at: datetime, source_type: str | None = None) -> int:
        unseen = await asyncio.to_thread(
            list_unseen,
            connector_instance_id=self.instance.id,
            run_started_at=run_started_at,
            source_type=source_type,
        )
        removed = 0
        for item in unseen:
            await asyncio.to_thread(
                delete_chunks_by_source,
                tenant_id=self.tenant_id,
                project_id=self.project_id,
                source_name=item.source_name,
                source_type=item.source_type,
            )
            await asyncio.to_thread(
                purge_item,
                connector_instance_id=self.instance.id,
                source_name=item.source_name,
                source_type=item.source_type,
            )
            removed += 1
        return removed
