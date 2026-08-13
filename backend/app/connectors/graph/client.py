"""Microsoft Graph HTTP client with pagination and retry-after handling."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.connectors.graph.errors import GraphAuthError, GraphNotFoundError, GraphRateLimitError

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


class GraphClient:
    def __init__(self, *, token: str, timeout: float = 60.0) -> None:
        self._token = token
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
                resp = await client.request(method, url, headers=self.headers, params=params)
                if resp.status_code == 429 and attempt < max_retries:
                    retry_after = int(resp.headers.get("Retry-After", "1"))
                    await asyncio.sleep(min(retry_after, 30))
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
