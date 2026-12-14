"""Shared pieces of the native Atlassian connectors (Jira, Confluence).

Both sync each configured scope (Jira project, Confluence space) from its own cursor in the
instance's scoped sync state, and both call one Atlassian site through a shared request budget.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import httpx

from app.connectors.crypto import decrypt_auth_data
from app.connectors.delta import build_scoped_sync_payload, get_scoped_sync_state
from app.connectors.rate_limit import SourceApiLimiter, get_api_limiter, parse_retry_after
from app.connectors.sync_lock import PermanentSyncError
from app.models.db import ConnectorInstance

REQUEST_TIMEOUT_SECONDS = 60
MAX_RATE_LIMIT_RETRIES = 3


class AtlassianSite:
    """HTTP to one Atlassian site: bearer token, a per-site budget shared by all workers, 429 retries."""

    def __init__(
        self,
        instance: ConnectorInstance,
        *,
        product: str,
        base_url_example: str,
        per_second: Callable[[], int],
        transport: httpx.AsyncBaseTransport | None = None,
        limiter: SourceApiLimiter | None = None,
    ) -> None:
        self.instance = instance
        self.product = product
        self.base_url_example = base_url_example
        self.per_second = per_second
        self.transport = transport
        self.limiter = limiter or get_api_limiter()

    def base_url(self) -> str:
        url = str(self.instance.config.get("base_url") or "").rstrip("/")
        if not url:
            raise PermanentSyncError(f"{self.product} base_url not configured (e.g. {self.base_url_example})")
        return url

    def headers(self) -> dict[str, str]:
        token = decrypt_auth_data(self.instance.auth_data_encrypted).get("access_token", "")
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS, transport=self.transport)

    async def send(self, client: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """One call drawn from the site's budget; a 429 pauses every worker on the site, then retries."""
        key = f"{self.product.lower()}:{self.base_url()}"
        per_second = self.per_second()
        for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
            await self.limiter.acquire(key, per_second=per_second)
            resp = await client.request(method, url, headers=self.headers(), **kwargs)
            if resp.status_code != 429 or attempt == MAX_RATE_LIMIT_RETRIES:
                return resp
            await self.limiter.report_retry_after(key, parse_retry_after(resp.headers.get("Retry-After")))
        return resp


def configured_scopes(instance: ConnectorInstance, key: str) -> list[str]:
    scopes: list[str] = []
    for raw in instance.config.get(key) or []:
        scope = str(raw).strip()
        if scope and scope not in scopes:
            scopes.append(scope)
    return scopes


def initial_scope_since(
    instance: ConnectorInstance,
    scopes: list[str],
    entity_backfill: dict[str, datetime | None],
    *,
    entity_kind: str,
) -> dict[str, datetime | None]:
    """Each scope starts from its cursor, or from the earlier window of an unresolved entity failure."""
    state = get_scoped_sync_state(instance)
    since: dict[str, datetime | None] = {}
    for scope in scopes:
        cursor = state.scope_cursors.get(scope)
        entity = f"{entity_kind}:{scope}"
        if entity in entity_backfill:
            backfill = entity_backfill[entity]
            cursor = None if cursor is None or backfill is None else min(cursor, backfill)
        since[scope] = cursor
    return since


def scope_cursor_payload(
    instance: ConnectorInstance,
    scopes: list[str],
    *,
    failed: list[str],
    newest: dict[str, datetime],
    since: dict[str, datetime | None],
    floor: dict[str, datetime] | None = None,
) -> str:
    """Staged cursors: failed scopes keep theirs; others advance to the newest item, never past a failed document."""
    state = get_scoped_sync_state(instance)
    floor = floor or {}
    cursors: dict[str, datetime] = {}
    for scope in scopes:
        existing = state.scope_cursors.get(scope)
        if scope in failed:
            if existing is not None:
                cursors[scope] = existing
            continue
        known = [value for value in (newest.get(scope), existing) if value is not None]
        candidate = max(known) if known else since.get(scope)
        scope_floor = floor.get(scope)
        if scope_floor is not None and (candidate is None or scope_floor < candidate):
            candidate = scope_floor
        if candidate is not None:
            cursors[scope] = candidate
    return build_scoped_sync_payload(scope_cursors=cursors, last_full_snapshot_at=state.last_full_snapshot_at)


def ceil_minute(value: datetime) -> datetime:
    """JQL and CQL compare at minute precision; round the window end up so no item is excluded."""
    floored = value.replace(second=0, microsecond=0)
    return floored if floored == value else floored + timedelta(minutes=1)
