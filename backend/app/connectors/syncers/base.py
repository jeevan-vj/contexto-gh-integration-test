from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.config import get_settings
from app.connectors.crypto import decrypt_auth_data
from app.connectors.delta import (
    ScopedSyncState,
    build_cursor_payload,
    build_scoped_sync_payload,
    compute_hash,
    get_cursor,
    get_item_hash,
    get_scoped_sync_state,
    list_unseen,
    purge_item,
    record_item,
    touch_item,
    write_cursor_payload,
)
from app.connectors.framework.models import ConnectorDocument
from app.ingestion.text import ingest_text_content
from app.logging import get_logger
from app.models.db import ConnectorInstance
from app.timeutil import utc_now_naive
from app.vectordb.delete import delete_chunks_by_source

logger = get_logger(__name__)

ProgressCallback = Callable[[str, int], None]
# (scope, updated_since, seen_at) -> (items indexed, newest provider timestamp seen)
ScopeSyncFn = Callable[[str, datetime | None, datetime], Awaitable[tuple[int, datetime | None]]]
DocumentSink = Callable[[ConnectorDocument], Awaitable[None]]
CursorSink = Callable[[str], None]


@dataclass
class SyncResult:
    items_synced: int = 0
    errors: list[str] = field(default_factory=list)


class BaseSyncer(ABC):
    def __init__(self, instance: ConnectorInstance, on_progress: ProgressCallback | None = None) -> None:
        self.instance = instance
        self.tenant_id = instance.tenant_id
        self.project_id = instance.project_id or 0
        self._auth_data: dict | None = None
        self._on_progress = on_progress
        # Set by the framework adapter: documents go to the index stage, cursors are staged.
        self._document_sink: DocumentSink | None = None
        self._cursor_sink: CursorSink | None = None

    def attach_framework_sinks(self, *, documents: DocumentSink, cursor: CursorSink) -> None:
        self._document_sink = documents
        self._cursor_sink = cursor

    def checkpoint_units(self) -> list[str]:
        """Independently resumable units (e.g. repos). Empty means ``sync()`` runs as one unit."""
        return []

    async def sync_unit(self, unit: str) -> SyncResult:
        raise TypeError(f"{type(self).__name__} has no checkpoint units")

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

        if self._document_sink is not None:
            await self._document_sink(
                ConnectorDocument(
                    source_name=source_name,
                    source_type=source_type,
                    text=text,
                    source_url=source_url,
                    updated_at=source_updated_at,
                    metadata=metadata,
                    ledger=False,
                )
            )
            return 1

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

    async def _write_cursor_payload(self, payload: str) -> None:
        if self._cursor_sink is not None:
            self._cursor_sink(payload)
            return
        await asyncio.to_thread(write_cursor_payload, self.instance.id, payload)

    async def _save_delta_cursor(self, cursor_dt: datetime) -> None:
        await self._write_cursor_payload(build_cursor_payload(cursor_dt))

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
        if self._document_sink is not None:
            return await self._emit_tracked_document(
                source_name=source_name,
                source_type=source_type,
                text=text,
                source_url=source_url,
                extra_metadata=extra_metadata,
                external_updated_at=external_updated_at,
                seen_at=seen_at,
            )

        if not text or not text.strip():
            await asyncio.to_thread(
                touch_item,
                connector_instance_id=self.instance.id,
                source_name=source_name,
                source_type=source_type,
                seen_at=seen_at,
                external_updated_at=external_updated_at,
            )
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

    async def _emit_tracked_document(
        self,
        *,
        source_name: str,
        source_type: str,
        text: str,
        source_url: str,
        extra_metadata: dict | None,
        external_updated_at: datetime | None,
        seen_at: datetime | None,
    ) -> int:
        # Touch now: a later _reconcile_deletes in the same sync must see this item as listed
        # even though the index stage has not processed it yet.
        await asyncio.to_thread(
            touch_item,
            connector_instance_id=self.instance.id,
            source_name=source_name,
            source_type=source_type,
            seen_at=seen_at,
            external_updated_at=external_updated_at,
        )
        if not text or not text.strip():
            return 0
        metadata = dict(extra_metadata or {})
        metadata.setdefault("provider", self.instance.connector_id)
        metadata.setdefault("connector_instance_id", self.instance.id)
        assert self._document_sink is not None
        await self._document_sink(
            ConnectorDocument(
                source_name=source_name,
                source_type=source_type,
                text=text,
                source_url=source_url,
                updated_at=external_updated_at,
                metadata=metadata,
                ledger=True,
                seen_at=seen_at,
            )
        )
        return 1

    async def _reconcile_deletes(
        self,
        *,
        run_started_at: datetime,
        source_type: str | None = None,
        source_name_prefix: str | None = None,
        exclude_prefixes: list[str] | None = None,
    ) -> int:
        """Delete ledger items not seen since run_started_at.

        Only call this after a complete listing of the matching items. A delta query
        returns a subset, so reconciling after one deletes unchanged evidence.
        """
        unseen = await asyncio.to_thread(
            list_unseen,
            connector_instance_id=self.instance.id,
            run_started_at=run_started_at,
            source_type=source_type,
            source_name_prefix=source_name_prefix,
        )
        if exclude_prefixes:
            unseen = [item for item in unseen if not item.source_name.startswith(tuple(exclude_prefixes))]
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

    def _full_snapshot_due(self, state: ScopedSyncState, now: datetime) -> bool:
        if state.last_full_snapshot_at is None:
            return True
        interval_hours = self.config.get(
            "full_reconcile_interval_hours",
            get_settings().connector_full_reconcile_interval_hours,
        )
        try:
            interval = timedelta(hours=float(interval_hours))
        except (TypeError, ValueError):
            interval = timedelta(hours=get_settings().connector_full_reconcile_interval_hours)
        return now - state.last_full_snapshot_at >= interval

    async def _run_scoped_delta_sync(
        self,
        *,
        scopes: list[str],
        source_type: str,
        scope_label: str,
        sync_scope: ScopeSyncFn,
    ) -> SyncResult:
        """Sync each scope from its own cursor and reconcile only complete listings.

        Item source names must start with ``f"{scope}/"``. A scope fetched without a
        cursor that finishes cleanly is a complete listing, so its unseen items are
        deleted. A failed scope keeps its items and its cursor. Scopes removed from
        config are cleaned up only by a complete snapshot with no errors.
        """
        run_started_at = utc_now_naive()
        state = get_scoped_sync_state(self.instance)
        full_snapshot = self._full_snapshot_due(state, run_started_at)
        scope_cursors = dict(state.scope_cursors)
        result = SyncResult()
        removed = 0

        for idx, scope in enumerate(scopes, 1):
            since = None if full_snapshot else scope_cursors.get(scope)
            self._report_progress(f"Syncing {scope_label} {scope} ({idx}/{len(scopes)})...", result.items_synced)
            try:
                count, newest = await sync_scope(scope, since, run_started_at)
            except Exception as exc:
                logger.exception(
                    "connector_scope_sync_error",
                    connector_id=self.instance.connector_id,
                    connector_instance_id=self.instance.id,
                    scope=scope,
                )
                result.errors.append(f"{scope}: {exc}")
                self._report_progress(f"Error on {scope}: {str(exc)[:80]}", result.items_synced)
                continue

            result.items_synced += count
            scope_cursors[scope] = newest or since or run_started_at
            if since is None:
                removed += await self._reconcile_deletes(
                    run_started_at=run_started_at,
                    source_type=source_type,
                    source_name_prefix=f"{scope}/",
                )

        last_full_snapshot_at = state.last_full_snapshot_at
        if full_snapshot and not result.errors:
            removed += await self._reconcile_deletes(
                run_started_at=run_started_at,
                source_type=source_type,
                exclude_prefixes=[f"{scope}/" for scope in scopes],
            )
            scope_cursors = {scope: cursor for scope, cursor in scope_cursors.items() if scope in scopes}
            last_full_snapshot_at = run_started_at

        if removed:
            self._report_progress(f"Removed {removed} deleted items", result.items_synced)
        await self._write_cursor_payload(
            build_scoped_sync_payload(scope_cursors=scope_cursors, last_full_snapshot_at=last_full_snapshot_at)
        )
        self._report_progress("Sync complete", result.items_synced)
        return result
