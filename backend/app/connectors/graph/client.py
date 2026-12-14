"""Microsoft Graph HTTP client with pagination, a shared request budget and Retry-After handling."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx

from app.connectors.graph.errors import GraphAuthError, GraphNotFoundError, GraphRateLimitError
from app.connectors.rate_limit import SourceApiLimiter, parse_retry_after

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
LOCAL_RETRY_AFTER_CAP_SECONDS = 30


class GraphClient:
    def __init__(
        self,
        *,
        token: str | None = None,
        token_provider: Callable[[], Awaitable[str]] | None = None,
        limiter: SourceApiLimiter | None = None,
        budget_key: str = "",
        per_second: int = 0,
        timeout: float = 60.0,
    ) -> None:
        if token is None and token_provider is None:
            raise ValueError("GraphClient needs a token or a token_provider")
        self._token = token or ""
        self._token_provider = token_provider
        self._limiter = limiter
        self._budget_key = budget_key
        self._per_second = per_second
        self._timeout = timeout

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
        }

    async def request(
        self,
        method: str,
        path_or_url: str,
        *,
        params: dict[str, Any] | None = None,
        max_retries: int = 3,
    ) -> httpx.Response:
        url = path_or_url if path_or_url.startswith("http") else f"{GRAPH_BASE}{path_or_url}"
        attempt = 0
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            while True:
                if self._token_provider is not None:
                    self._token = await self._token_provider()
                if self._limiter is not None:
                    await self._limiter.acquire(self._budget_key, per_second=self._per_second)
                resp = await client.request(method, url, headers=self.headers, params=params)
                if resp.status_code == 429 and attempt < max_retries:
                    retry_after = parse_retry_after(resp.headers.get("Retry-After"))
                    if self._limiter is not None:
                        await self._limiter.report_retry_after(self._budget_key, retry_after)
                    else:
                        await asyncio.sleep(min(retry_after, LOCAL_RETRY_AFTER_CAP_SECONDS))
                    attempt += 1
                    continue
                if resp.status_code in (401, 403):
                    raise GraphAuthError(f"Graph {method} {url} failed: {resp.status_code}", status_code=resp.status_code)
                if resp.status_code == 404:
                    raise GraphNotFoundError(f"Graph resource not found: {url}", status_code=404)
                if resp.status_code == 429:
                    raise GraphRateLimitError("Graph rate limit exceeded", status_code=429)
                resp.raise_for_status()
                return resp

    async def get_json(self, path_or_url: str, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = await self.request("GET", path_or_url, params=params)
        return resp.json()

    async def get_bytes(self, path_or_url: str) -> bytes:
        resp = await self.request("GET", path_or_url)
        return resp.content

    async def paginate(self, path: str, *, params: dict[str, Any] | None = None) -> AsyncIterator[dict[str, Any]]:
        url: str | None = path if path.startswith("http") else f"{GRAPH_BASE}{path}"
        while url:
            payload = await self.get_json(url, params=params if url == path or not url.startswith("http") else None)
            for item in payload.get("value", []):
                yield item
            url = payload.get("@odata.nextLink")
            params = None
