"""Confluence webhook handler.

Full and scheduled Confluence syncs run through ``app.connectors.native.confluence.ConfluenceConnector``
on the connector framework. This syncer only exists so webhook dispatch has a handler.
"""

from __future__ import annotations

from typing import Any

from app.connectors.syncers.base import BaseSyncer, SyncResult


class ConfluenceSyncer(BaseSyncer):
    async def sync(self) -> SyncResult:
        raise RuntimeError("Confluence full sync runs on the connector framework (ConfluenceConnector)")

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        return SyncResult()
