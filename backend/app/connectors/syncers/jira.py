"""Jira webhook handler.

Full and scheduled Jira syncs run through ``app.connectors.native.jira.JiraConnector`` on the
connector framework. This syncer only exists so webhook dispatch has a handler.
"""

from __future__ import annotations

from typing import Any

from app.connectors.syncers.base import BaseSyncer, SyncResult


class JiraSyncer(BaseSyncer):
    async def sync(self) -> SyncResult:
        raise RuntimeError("Jira full sync runs on the connector framework (JiraConnector)")

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        return SyncResult()
