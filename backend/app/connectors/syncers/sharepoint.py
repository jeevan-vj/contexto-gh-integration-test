"""SharePoint connector syncer (Microsoft Graph delta API)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.connectors.delta import get_item_hash, purge_item, record_item, touch_item
from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.ingestion.documents import ingest_document_file, supported_document_suffixes
from app.logging import get_logger
from app.models.db import ConnectorInstance, SessionLocal
from app.vectordb.delete import delete_chunks_by_source

logger = get_logger(__name__)

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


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

    async def _get_graph_token(self, client: httpx.AsyncClient) -> str:
        settings = get_settings()
        if not settings.sharepoint_tenant_id:
            raise ValueError("SHAREPOINT_TENANT_ID is required")
        if not settings.sharepoint_client_id or not settings.sharepoint_client_secret:
            raise ValueError("SHAREPOINT_CLIENT_ID and SHAREPOINT_CLIENT_SECRET are required")

        token_url = (
            f"https://login.microsoftonline.com/{settings.sharepoint_tenant_id}/oauth2/v2.0/token"
        )
        resp = await client.post(
            token_url,
            data={
                "client_id": settings.sharepoint_client_id,
                "client_secret": settings.sharepoint_client_secret,
                "scope": "https://graph.microsoft.com/.default",
                "grant_type": "client_credentials",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        resp.raise_for_status()
        token = resp.json().get("access_token")
        if not token:
            raise ValueError("Unable to acquire Microsoft Graph token")
        return token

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
        cursor_state = self._cursor_state()
        delta_links: dict[str, str] = dict(cursor_state.get("delta_links") or {})
        run_started_at = datetime.utcnow()
        max_updated_at = self._get_delta_cursor()
        result = SyncResult()

        async with httpx.AsyncClient(timeout=60) as client:
            token = await self._get_graph_token(client)
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

            for site_ref in configured_sites:
                try:
                    site_id = await self._resolve_site_id(client, headers, site_ref)
                    drives = await self._list_drives(client, headers, site_id)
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
                        count, new_delta_link, drive_max = await self._sync_drive_delta(
                            client=client,
                            headers=headers,
                            site_id=site_id,
                            drive_id=drive_id,
                            delta_link=current_delta,
                            seen_at=run_started_at,
                        )
                        result.items_synced += count
                        if new_delta_link:
                            delta_links[key] = new_delta_link
                        if drive_max and (max_updated_at is None or drive_max > max_updated_at):
                            max_updated_at = drive_max
                except Exception as exc:
                    logger.exception("sharepoint_site_sync_error", site=site_ref)
                    result.errors.append(f"{site_ref}: {exc}")

        cursor_payload = {
            "last_synced_at": (max_updated_at or run_started_at).replace(tzinfo=UTC).isoformat(),
            "delta_links": delta_links,
        }
        await asyncio.to_thread(self._save_cursor_state, cursor_payload)
        self._report_progress("Sync complete", result.items_synced)
        return result

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        return SyncResult()

    async def _resolve_site_id(
        self,
        client: httpx.AsyncClient,
        headers: dict[str, str],
        site_ref: str,
    ) -> str:
        if "," in site_ref:
            return site_ref
        if site_ref.startswith("https://"):
            parsed = urlparse(site_ref)
            host = parsed.netloc
            path = parsed.path.rstrip("/")
            lookup = f"{host}:{path}" if path else host
            resp = await client.get(f"{GRAPH_BASE}/sites/{lookup}", headers=headers)
            resp.raise_for_status()
            return str(resp.json().get("id") or "")
        return site_ref

    async def _list_drives(
        self,
        client: httpx.AsyncClient,
        headers: dict[str, str],
        site_id: str,
    ) -> list[dict[str, Any]]:
        resp = await client.get(f"{GRAPH_BASE}/sites/{site_id}/drives", headers=headers)
        resp.raise_for_status()
        return list(resp.json().get("value", []))

    async def _sync_drive_delta(
        self,
        *,
        client: httpx.AsyncClient,
        headers: dict[str, str],
        site_id: str,
        drive_id: str,
        delta_link: str | None,
        seen_at: datetime,
    ) -> tuple[int, str | None, datetime | None]:
        url = delta_link or f"{GRAPH_BASE}/drives/{drive_id}/root/delta"
        count = 0
        latest_delta_link = delta_link
        max_updated_at: datetime | None = None

        while url:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            payload = resp.json()
            items = payload.get("value", [])

            for item in items:
                item_id = str(item.get("id") or "")
                name = str(item.get("name") or "")
                if not item_id or not name:
                    continue

                source_name = f"{site_id}/{drive_id}/{item_id}/{name}"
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
                if updated_at and (max_updated_at is None or updated_at > max_updated_at):
                    max_updated_at = updated_at

                bytes_content = await self._download_drive_item(client, headers, drive_id, item)
                if not bytes_content:
                    continue

                content_hash = hashlib.sha256(bytes_content).hexdigest()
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

    async def _download_drive_item(
        self,
        client: httpx.AsyncClient,
        headers: dict[str, str],
        drive_id: str,
        item: dict[str, Any],
    ) -> bytes | None:
        direct_url = str(item.get("@microsoft.graph.downloadUrl") or "")
        if direct_url:
            resp = await client.get(direct_url)
            if resp.status_code == 200:
                return resp.content

        item_id = str(item.get("id") or "")
        if not item_id:
            return None
        resp = await client.get(f"{GRAPH_BASE}/drives/{drive_id}/items/{item_id}/content", headers=headers)
        if resp.status_code != 200:
            return None
        return resp.content

    async def _ingest_downloaded_file(
        self,
        *,
        bytes_content: bytes,
        filename: str,
        source_name: str,
        source_url: str,
    ) -> int:
        suffix = Path(filename).suffix.lower()
        with tempfile.NamedTemporaryFile(delete=True, suffix=suffix) as tmp:
            tmp.write(bytes_content)
            tmp.flush()
            return await asyncio.to_thread(
                ingest_document_file,
                file_path=Path(tmp.name),
                tenant_id=self.tenant_id,
                project_id=self.project_id,
                source_url=source_url,
                source_name=source_name,
                source_type="sharepoint_document",
            )


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)
    except ValueError:
        return None
