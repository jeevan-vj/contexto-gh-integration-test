"""SharePoint connector syncer (Microsoft Graph delta API + modern pages)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import html2text
from sqlalchemy import select

from app.config import get_settings
from app.connectors.delta import get_item_hash, purge_item, record_item, touch_item
from app.connectors.graph.auth import acquire_graph_token_for_instance
from app.connectors.graph.client import GraphClient
from app.connectors.graph.errors import GraphAuthError, GraphNotFoundError
from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.indexing.cocoindex_pilot import CanonicalSourceRecord, index_canonical_record
from app.ingestion.documents import extract_document_text, supported_document_suffixes
from app.logging import get_logger
from app.models.db import ConnectorInstance, SessionLocal
from app.timeutil import utc_now_naive
from app.vectordb.delete import delete_chunks_by_source

logger = get_logger(__name__)

_HTML_CONVERTER = html2text.HTML2Text()
_HTML_CONVERTER.ignore_links = False
_HTML_CONVERTER.ignore_images = True


class SharePointSyncer(BaseSyncer):
    def _cursor_state(self) -> dict[str, Any]:
        if not self.instance.sync_cursor:
            return {}
        try:
            payload = json.loads(self.instance.sync_cursor)
        except (json.JSONDecodeError, TypeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def _save_cursor_state(self, state: dict[str, Any]) -> None:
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
        configured_sites = [
            str(site).strip()
            for site in (self.config.get("sites") or self.config.get("site_urls") or [])
            if str(site).strip()
        ]
        if not configured_sites:
            self._report_progress("No SharePoint sites configured", 0)
            return SyncResult()

        configured_libraries = {
            str(name).strip().lower() for name in (self.config.get("libraries") or []) if str(name).strip()
        }
        source_types = set(self.config.get("source_types") or ["documents"])
        include_documents = "documents" in source_types
        include_pages = "pages" in source_types and get_settings().m365_sharepoint_pages_enabled

        cursor_state = self._cursor_state()
        delta_links: dict[str, str] = dict(cursor_state.get("delta_links") or {})
        page_checkpoints: dict[str, str] = dict(cursor_state.get("page_checkpoints") or {})
        run_started_at = utc_now_naive()
        max_updated_at = self._get_delta_cursor()
        result = SyncResult()
        drive_success: dict[str, bool] = {}

        token = await acquire_graph_token_for_instance(self.instance)
        graph = GraphClient(token=token)

        for site_ref in configured_sites:
            try:
                site_id = await self._resolve_site_id(graph, site_ref)
                site_url = await self._resolve_site_web_url(graph, site_id, site_ref)

                if include_documents:
                    drives = await self._list_drives(graph, site_id)
                    for drive in drives:
                        drive_name = str(drive.get("name") or "")
                        if configured_libraries and drive_name.lower() not in configured_libraries:
                            continue
                        drive_id = str(drive.get("id") or "")
                        if not drive_id:
                            continue
                        key = f"{site_id}:{drive_id}"
                        current_delta = delta_links.get(key)
                        self._report_progress(
                            f"Syncing SharePoint drive {drive_name} ({site_ref})...",
                            result.items_synced,
                        )
                        try:
                            count, new_delta_link, drive_max = await self._sync_drive_delta(
                                graph=graph,
                                site_id=site_id,
                                drive_id=drive_id,
                                delta_link=current_delta,
                                seen_at=run_started_at,
                            )
                            result.items_synced += count
                            drive_success[key] = True
                            if new_delta_link:
                                delta_links[key] = new_delta_link
                            if drive_max and (max_updated_at is None or drive_max > max_updated_at):
                                max_updated_at = drive_max
                        except GraphAuthError as exc:
                            drive_success[key] = False
                            result.errors.append(f"{site_ref}/{drive_name}: {exc}")
                        except Exception as exc:
                            drive_success[key] = False
                            logger.exception("sharepoint_drive_sync_error", site=site_ref, drive=drive_name)
                            result.errors.append(f"{site_ref}/{drive_name}: {exc}")

                if include_pages:
                    self._report_progress(f"Syncing SharePoint pages ({site_ref})...", result.items_synced)
                    try:
                        page_count, checkpoint = await self._sync_site_pages(
                            graph=graph,
                            site_id=site_id,
                            site_url=site_url,
                            checkpoint=page_checkpoints.get(site_id),
                            seen_at=run_started_at,
                        )
                        result.items_synced += page_count
                        page_checkpoints[site_id] = checkpoint
                    except Exception as exc:
                        logger.exception("sharepoint_pages_sync_error", site=site_ref)
                        result.errors.append(f"{site_ref} pages: {exc}")
            except Exception as exc:
                logger.exception("sharepoint_site_sync_error", site=site_ref)
                result.errors.append(f"{site_ref}: {exc}")

        if not result.errors:
            cursor_payload = {
                "last_synced_at": (max_updated_at or run_started_at).replace(tzinfo=UTC).isoformat(),
                "delta_links": delta_links,
                "page_checkpoints": page_checkpoints,
            }
            await asyncio.to_thread(self._save_cursor_state, cursor_payload)
        elif all(drive_success.values()) and drive_success:
            cursor_payload = {
                "last_synced_at": (max_updated_at or run_started_at).replace(tzinfo=UTC).isoformat(),
                "delta_links": delta_links,
                "page_checkpoints": page_checkpoints,
            }
            await asyncio.to_thread(self._save_cursor_state, cursor_payload)

        self._report_progress("Sync complete", result.items_synced)
        return result

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        return SyncResult()

    async def _resolve_site_id(self, graph: GraphClient, site_ref: str) -> str:
        if "," in site_ref:
            return site_ref
        if site_ref.startswith("https://"):
            parsed = urlparse(site_ref)
            host = parsed.netloc
            path = parsed.path.rstrip("/")
            lookup = f"{host}:{path}" if path else host
            data = await graph.get_json(f"/sites/{lookup}")
            return str(data.get("id") or "")
        data = await graph.get_json(f"/sites/{site_ref}")
        return str(data.get("id") or site_ref)

    async def _resolve_site_web_url(self, graph: GraphClient, site_id: str, site_ref: str) -> str:
        if site_ref.startswith("https://"):
            return site_ref.rstrip("/")
        try:
            data = await graph.get_json(f"/sites/{site_id}")
            return str(data.get("webUrl") or site_ref).rstrip("/")
        except GraphNotFoundError:
            return site_ref

    async def _list_drives(self, graph: GraphClient, site_id: str) -> list[dict[str, Any]]:
        data = await graph.get_json(f"/sites/{site_id}/drives")
        return list(data.get("value", []))

    async def _sync_drive_delta(
        self,
        *,
        graph: GraphClient,
        site_id: str,
        drive_id: str,
        delta_link: str | None,
        seen_at: datetime,
    ) -> tuple[int, str | None, datetime | None]:
        url = delta_link or f"/drives/{drive_id}/root/delta"
        count = 0
        latest_delta_link = delta_link
        max_updated_at: datetime | None = None

        while url:
            payload = await graph.get_json(url)
            items = payload.get("value", [])

            for item in items:
                item_id = str(item.get("id") or "")
                name = str(item.get("name") or "")
                if not item_id or not name:
                    continue

                source_name = f"{site_id}/{drive_id}/{item_id}"
                source_type = "sharepoint_document"
                if item.get("deleted"):
                    await asyncio.to_thread(
                        delete_chunks_by_source,
                        tenant_id=self.tenant_id,
                        project_id=self.project_id,
                        source_name=source_name,
                        source_type=source_type,
                    )
                    await asyncio.to_thread(
                        purge_item,
                        connector_instance_id=self.instance.id,
                        source_name=source_name,
                        source_type=source_type,
                    )
                    continue

                if item.get("folder"):
                    continue
                if not item.get("file"):
                    continue

                suffix = Path(name).suffix.lower()
                if suffix not in supported_document_suffixes():
                    continue

                updated_at = _parse_datetime(item.get("lastModifiedDateTime"))
                etag = str(item.get("eTag") or item.get("cTag") or "")
                if updated_at and (max_updated_at is None or updated_at > max_updated_at):
                    max_updated_at = updated_at

                bytes_content = await self._download_drive_item(graph, drive_id, item)
                if not bytes_content:
                    continue

                content_hash = hashlib.sha256(bytes_content + etag.encode()).hexdigest()
                existing_hash = await asyncio.to_thread(
                    get_item_hash,
                    connector_instance_id=self.instance.id,
                    source_name=source_name,
                    source_type=source_type,
                )
                if existing_hash == content_hash:
                    await asyncio.to_thread(
                        touch_item,
                        connector_instance_id=self.instance.id,
                        source_name=source_name,
                        source_type=source_type,
                        seen_at=seen_at,
                        external_updated_at=updated_at,
                    )
                    continue

                source_url = str(item.get("webUrl") or "")
                indexed = await self._ingest_downloaded_file(
                    bytes_content=bytes_content,
                    filename=name,
                    source_name=source_name,
                    source_url=source_url,
                    source_updated_at=updated_at,
                )
                count += indexed
                await asyncio.to_thread(
                    record_item,
                    connector_instance_id=self.instance.id,
                    source_name=source_name,
                    source_type=source_type,
                    content_hash=content_hash,
                    external_updated_at=updated_at,
                    seen_at=seen_at,
                )

            next_link = payload.get("@odata.nextLink")
            latest_delta_link = payload.get("@odata.deltaLink", latest_delta_link)
            url = next_link

        return count, latest_delta_link, max_updated_at

    async def _sync_site_pages(
        self,
        *,
        graph: GraphClient,
        site_id: str,
        site_url: str,
        checkpoint: str | None,
        seen_at: datetime,
    ) -> tuple[int, str]:
        count = 0
        latest_checkpoint = checkpoint or ""
        async for page in graph.paginate(f"/sites/{site_id}/pages"):
            page_id = str(page.get("id") or "")
            if not page_id:
                continue
            modified = str(page.get("lastModifiedDateTime") or "")
            if checkpoint and modified and modified <= checkpoint:
                continue

            source_name = f"{site_id}/pages/{page_id}"
            source_type = "sharepoint_page"
            title = str(page.get("title") or page.get("name") or page_id)
            web_url = str(page.get("webUrl") or f"{site_url}/SitePages/{page.get('name', page_id)}")

            detail = await graph.get_json(f"/sites/{site_id}/pages/{page_id}/microsoft.graph.sitePage")
            canvas = detail.get("canvasLayout") or {}
            text = _normalize_page_text(title, canvas)
            if not text.strip():
                continue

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
                        source_url=web_url,
                        text=text,
                        source_updated_at=updated_at,
                        metadata={
                            "title": title,
                            "author": str((detail.get("createdBy") or {}).get("user", {}).get("displayName") or ""),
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
            if modified and modified > latest_checkpoint:
                latest_checkpoint = modified
        return count, latest_checkpoint

    async def _download_drive_item(
        self,
        graph: GraphClient,
        drive_id: str,
        item: dict[str, Any],
    ) -> bytes | None:
        direct_url = str(item.get("@microsoft.graph.downloadUrl") or "")
        if direct_url:
            return await graph.get_bytes(direct_url)

        item_id = str(item.get("id") or "")
        if not item_id:
            return None
        return await graph.get_bytes(f"/drives/{drive_id}/items/{item_id}/content")

    async def _ingest_downloaded_file(
        self,
        *,
        bytes_content: bytes,
        filename: str,
        source_name: str,
        source_url: str,
        source_updated_at: datetime | None,
    ) -> int:
        suffix = Path(filename).suffix.lower()
        with tempfile.NamedTemporaryFile(delete=True, suffix=suffix) as tmp:
            tmp.write(bytes_content)
            tmp.flush()
            text = await asyncio.to_thread(extract_document_text, Path(tmp.name))
            if not text.strip():
                return 0
            return await asyncio.to_thread(
                index_canonical_record,
                CanonicalSourceRecord(
                    tenant_id=self.tenant_id,
                    project_id=self.project_id,
                    source_type="sharepoint_document",
                    source_name=source_name,
                    source_url=source_url,
                    text=text,
                    source_updated_at=source_updated_at,
                    metadata={"filename": filename},
                ),
            )


def _normalize_page_text(title: str, canvas: dict[str, Any]) -> str:
    parts = [f"# {title}"]
    for section in canvas.get("horizontalSections", []) or []:
        for column in section.get("columns", []) or []:
            for webpart in column.get("webparts", []) or []:
                inner = webpart.get("innerHtml") or webpart.get("data") or ""
                if isinstance(inner, dict):
                    inner = json.dumps(inner)
                if inner:
                    parts.append(_HTML_CONVERTER.handle(str(inner)))
    return "\n\n".join(part.strip() for part in parts if part and str(part).strip())


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)
    except ValueError:
        return None
