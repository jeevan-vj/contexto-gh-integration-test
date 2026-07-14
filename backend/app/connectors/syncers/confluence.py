"""Confluence connector syncer.

Fetches spaces and pages via Confluence REST API. Converts HTML body to plain text.
"""

from __future__ import annotations

from datetime import UTC, datetime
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

        run_started_at = datetime.utcnow()
        cursor = self._get_delta_cursor()
        base_url = self._base_url()
        result = SyncResult()
        total = len(spaces)
        max_updated_at = cursor

        async with httpx.AsyncClient(timeout=60) as client:
            for idx, space_key in enumerate(spaces, 1):
                try:
                    self._report_progress(
                        f"Syncing space {space_key} ({idx}/{total})...",
                        result.items_synced,
                    )
                    n, space_max_updated = await self._sync_space(
                        client=client,
                        base_url=base_url,
                        space_key=space_key,
                        updated_since=cursor,
                        seen_at=run_started_at,
                    )
                    result.items_synced += n
                    if space_max_updated and (max_updated_at is None or space_max_updated > max_updated_at):
                        max_updated_at = space_max_updated
                except Exception as exc:
                    msg = f"{space_key}: {exc}"
                    logger.exception("confluence_sync_space_error", space_key=space_key)
                    result.errors.append(msg)
                    self._report_progress(f"Error on {space_key}: {str(exc)[:80]}", result.items_synced)

        removed = await self._reconcile_deletes(run_started_at=run_started_at, source_type="confluence_page")
        if removed:
            self._report_progress(f"Removed {removed} deleted Confluence pages", result.items_synced)
        await self._save_delta_cursor(max_updated_at or run_started_at)
        self._report_progress("Sync complete", result.items_synced)
        return result

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        result = SyncResult()
        return result

    async def _sync_space(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        space_key: str,
        updated_since: datetime | None,
        seen_at: datetime,
    ) -> tuple[int, datetime | None]:
        count = 0
        start = 0
        limit = 25
        max_updated_at = updated_since

        while True:
            cql = f'space="{space_key}" and type=page'
            if updated_since:
                cql += f' and lastmodified >= "{updated_since.strftime("%Y-%m-%d %H:%M")}"'
            resp = await client.get(
                f"{base_url}/rest/api/content/search",
                headers=self._headers(),
                params={
                    "cql": cql,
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
                updated_at = _parse_confluence_datetime(page.get("version", {}).get("when"))
                if updated_at and (max_updated_at is None or updated_at > max_updated_at):
                    max_updated_at = updated_at
                source_url = f"{base_url}/pages/viewpage.action?pageId={page_id}"
                n = await self._ingest_if_changed(
                    text=f"# {title}\n\n{text_content}",
                    source_name=f"{space_key}/{page_id}",
                    source_type="confluence_page",
                    source_url=source_url,
                    extra_metadata={
                        "space_key": space_key,
                        "page_id": page_id,
                        "title": title,
                    },
                    external_updated_at=updated_at,
                    seen_at=seen_at,
                )
                count += n

            if size < limit or not results:
                break
            start += limit

        logger.info("confluence_space_synced", space_key=space_key, count=count)
        return count, max_updated_at


def _parse_confluence_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)
    except ValueError:
        return None
