"""Microsoft OneNote page syncer (delegated polling)."""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from typing import Any

import html2text
from sqlalchemy import select

from app.config import get_settings
from app.connectors.delta import get_item_hash, record_item, touch_item
from app.connectors.graph.auth import acquire_graph_token_for_instance
from app.connectors.graph.client import GraphClient
from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.indexing.cocoindex_pilot import CanonicalSourceRecord, index_canonical_record
from app.logging import get_logger
from app.models.db import ConnectorInstance, SessionLocal
from app.timeutil import utc_now_naive

logger = get_logger(__name__)

_HTML = html2text.HTML2Text()
_HTML.ignore_links = False
_HTML.ignore_images = True


class OneNoteSyncer(BaseSyncer):
    def _checkpoint_state(self) -> dict[str, Any]:
        if not self.instance.sync_cursor:
            return {}
        try:
            payload = json.loads(self.instance.sync_cursor)
        except (json.JSONDecodeError, TypeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def _save_checkpoint_state(self, state: dict[str, Any]) -> None:
        db = SessionLocal()
        try:
            inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == self.instance.id))
            if not inst:
                return
            inst.sync_cursor = json.dumps(state)
            db.commit()
        finally:
            db.close()

    async def sync(self) -> SyncResult:
        if not get_settings().m365_onenote_enabled:
            return SyncResult(errors=["OneNote connector disabled"])

        sections = self.config.get("onenote_sections") or self.config.get("sections") or []
        if not sections:
            self._report_progress("No OneNote sections configured", 0)
            return SyncResult()

        token = await acquire_graph_token_for_instance(self.instance)
        graph = GraphClient(token=token)
        checkpoints = dict(self._checkpoint_state().get("section_checkpoints") or {})
        run_started_at = utc_now_naive()
        result = SyncResult()
        listed_sections: list[str] = []

        for entry in sections:
            owner = str(entry.get("owner") or "me")
            notebook_id = str(entry.get("notebook_id") or entry.get("notebookId") or "")
            section_id = str(entry.get("section_id") or entry.get("sectionId") or entry.get("id") or "")
            if not notebook_id or not section_id:
                continue
            key = f"{owner}/{notebook_id}/{section_id}"
            since = checkpoints.get(key)
            self._report_progress(f"Syncing OneNote section {key}...", result.items_synced)
            try:
                count, latest = await self._sync_section_pages(
                    graph=graph,
                    owner=owner,
                    notebook_id=notebook_id,
                    section_id=section_id,
                    since=since,
                    seen_at=run_started_at,
                )
                result.items_synced += count
                if latest:
                    checkpoints[key] = latest
                listed_sections.append(key)
            except Exception as exc:
                logger.exception("onenote_section_sync_error", section=key)
                result.errors.append(f"{key}: {exc}")

        if not result.errors:
            # Every page in a listed section is touched, so reconcile per listed section only.
            for key in listed_sections:
                await self._reconcile_deletes(
                    run_started_at=run_started_at,
                    source_type="onenote_page",
                    source_name_prefix=f"{key}/",
                )
            await asyncio.to_thread(
                self._save_checkpoint_state,
                {"section_checkpoints": checkpoints, "last_synced_at": run_started_at.isoformat()},
            )
        self._report_progress("OneNote sync complete", result.items_synced)
        return result

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        return SyncResult()

    async def _sync_section_pages(
        self,
        *,
        graph: GraphClient,
        owner: str,
        notebook_id: str,
        section_id: str,
        since: str | None,
        seen_at: datetime,
    ) -> tuple[int, str | None]:
        count = 0
        latest: str | None = since
        base = f"/users/{owner}/onenote/notebooks/{notebook_id}/sections/{section_id}/pages"
        async for page in graph.paginate(base):
            page_id = str(page.get("id") or "")
            if not page_id:
                continue
            modified = str(page.get("lastModifiedDateTime") or "")
            if since and modified and modified <= since:
                await asyncio.to_thread(
                    touch_item,
                    connector_instance_id=self.instance.id,
                    source_name=f"{owner}/{notebook_id}/{section_id}/{page_id}",
                    source_type="onenote_page",
                    seen_at=seen_at,
                    external_updated_at=_parse_datetime(modified),
                )
                continue

            html = await graph.get_bytes(f"{base}/{page_id}/content")
            text = _normalize_page_html(page, html.decode("utf-8", errors="ignore"))
            source_name = f"{owner}/{notebook_id}/{section_id}/{page_id}"
            source_type = "onenote_page"
            content_hash = hashlib.sha256(text.encode()).hexdigest()
            existing_hash = await asyncio.to_thread(
                get_item_hash,
                connector_instance_id=self.instance.id,
                source_name=source_name,
                source_type=source_type,
            )
            updated_at = _parse_datetime(modified)
            if existing_hash == content_hash:
                await asyncio.to_thread(
                    touch_item,
                    connector_instance_id=self.instance.id,
                    source_name=source_name,
                    source_type=source_type,
                    seen_at=seen_at,
                    external_updated_at=updated_at,
                )
            else:
                indexed = await asyncio.to_thread(
                    index_canonical_record,
                    CanonicalSourceRecord(
                        tenant_id=self.tenant_id,
                        project_id=self.project_id,
                        source_type=source_type,
                        source_name=source_name,
                        source_url=str(page.get("links", {}).get("oneNoteWebUrl", {}).get("href") or ""),
                        text=text,
                        source_updated_at=updated_at,
                        metadata={
                            "title": str(page.get("title") or ""),
                            "notebook_id": notebook_id,
                            "section_id": section_id,
                        },
                    ),
                )
                count += 1 if indexed else 0
                await asyncio.to_thread(
                    record_item,
                    connector_instance_id=self.instance.id,
                    source_name=source_name,
                    source_type=source_type,
                    content_hash=content_hash,
                    external_updated_at=updated_at,
                    seen_at=seen_at,
                )
            if modified and (latest is None or modified > latest):
                latest = modified
        return count, latest


def _normalize_page_html(page: dict[str, Any], html: str) -> str:
    title = str(page.get("title") or "Untitled")
    body = _HTML.handle(html)
    return f"# {title}\n\n{body}".strip()


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)
    except ValueError:
        return None
