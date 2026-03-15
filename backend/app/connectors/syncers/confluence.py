"""Confluence connector syncer.

Fetches spaces and pages via Confluence REST API. Converts HTML body to plain text.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.logging import get_logger

logger = get_logger(__name__)


def _html_to_text(html: str) -> str:
    """Convert Confluence HTML/storage format to plain text."""
    if not html or not html.strip():
        return ""
    try:
        import html2text
        h = html2text.HTML2Text()
        h.ignore_links = False
        h.ignore_images = True
        h.body_width = 0
        return h.handle(html).strip()
    except Exception:
        import re
        return re.sub(r"<[^>]+>", " ", html).strip()


class ConfluenceSyncer(BaseSyncer):
    def _base_url(self) -> str:
        url = (self.config.get("base_url") or "").rstrip("/")
        if not url:
            raise ValueError("Confluence base_url not configured (e.g. https://your-domain.atlassian.net/wiki)")
        return url

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        }

    async def sync(self) -> SyncResult:
        spaces = self.config.get("spaces", [])
        if not spaces:
            self._report_progress("No spaces configured", 0)
            return SyncResult()

        base_url = self._base_url()
        result = SyncResult()
        total = len(spaces)

        async with httpx.AsyncClient(timeout=60) as client:
            for idx, space_key in enumerate(spaces, 1):
                try:
                    self._report_progress(
                        f"Syncing space {space_key} ({idx}/{total})...",
                        result.items_synced,
                    )
                    n = await self._sync_space(client, base_url, space_key)
                    result.items_synced += n
                except Exception as exc:
                    msg = f"{space_key}: {exc}"
                    logger.exception("confluence_sync_space_error", space_key=space_key)
                    result.errors.append(msg)
                    self._report_progress(f"Error on {space_key}: {str(exc)[:80]}", result.items_synced)

        self._report_progress("Sync complete", result.items_synced)
        return result

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        result = SyncResult()
        return result

    async def _sync_space(
        self, client: httpx.AsyncClient, base_url: str, space_key: str
    ) -> int:
        count = 0
        start = 0
        limit = 25

        while True:
            resp = await client.get(
                f"{base_url}/rest/api/content",
                headers=self._headers(),
                params={
                    "spaceKey": space_key,
                    "type": "page",
                    "start": start,
                    "limit": limit,
                    "expand": "body.storage,version",
                },
            )
            if resp.status_code != 200:
                resp.raise_for_status()
            data = resp.json()
            results = data.get("results", [])
            size = data.get("size", 0)

            for page in results:
                page_id = page.get("id", "")
                title = page.get("title", "Untitled")
                body = page.get("body", {}).get("storage", {}).get("value", "")
                text_content = _html_to_text(body)
                if not text_content.strip():
                    text_content = title
                source_url = f"{base_url}/pages/viewpage.action?pageId={page_id}"
                n = await self._ingest_text(
                    text=f"# {title}\n\n{text_content}",
                    source_name=f"{space_key}/{title}",
                    source_type="confluence_page",
                    source_url=source_url,
                    extra_metadata={
                        "space_key": space_key,
                        "page_id": page_id,
                        "title": title,
                    },
                )
                count += n

            if size < limit:
                break
            start += limit

        logger.info("confluence_space_synced", space_key=space_key, count=count)
        return count
