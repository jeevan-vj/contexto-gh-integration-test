"""Microsoft Teams channel thread syncer."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.connectors.delta import compute_hash, get_item_hash, purge_item, record_item, touch_item
from app.connectors.graph.auth import acquire_graph_token_for_instance
from app.connectors.graph.client import GraphClient
from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.indexing.cocoindex_pilot import CanonicalSourceRecord, index_canonical_record
from app.logging import get_logger
from app.models.db import ConnectorInstance, SessionLocal
from app.timeutil import utc_now_naive
from app.vectordb.delete import delete_chunks_by_source

logger = get_logger(__name__)


class TeamsSyncer(BaseSyncer):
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
        if not get_settings().m365_teams_enabled:
            return SyncResult(errors=["Teams connector disabled"])

        channels = self.config.get("teams_channels") or self.config.get("channels") or []
        if not channels:
            self._report_progress("No Teams channels configured", 0)
            return SyncResult()

        token = await acquire_graph_token_for_instance(self.instance)
        graph = GraphClient(token=token)
        checkpoints = dict(self._checkpoint_state().get("channel_checkpoints") or {})
        run_started_at = utc_now_naive()
        result = SyncResult()

        for entry in channels:
            team_id = str(entry.get("team_id") or entry.get("teamId") or "")
            channel_id = str(entry.get("channel_id") or entry.get("channelId") or entry.get("id") or "")
            if not team_id or not channel_id:
                continue
            key = f"{team_id}/{channel_id}"
            since = checkpoints.get(key)
            self._report_progress(f"Syncing Teams channel {key}...", result.items_synced)
            try:
                count, latest = await self._sync_channel_threads(
                    graph=graph,
                    team_id=team_id,
                    channel_id=channel_id,
                    since=since,
                    seen_at=run_started_at,
                )
                result.items_synced += count
                if latest:
                    checkpoints[key] = latest
            except Exception as exc:
                logger.exception("teams_channel_sync_error", channel=key)
                result.errors.append(f"{key}: {exc}")

        if not result.errors:
            await asyncio.to_thread(
                self._save_checkpoint_state,
                {"channel_checkpoints": checkpoints, "last_synced_at": run_started_at.isoformat()},
            )
        self._report_progress("Teams sync complete", result.items_synced)
        return result

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        if not get_settings().m365_teams_notifications_enabled:
            return SyncResult()
        team_id = str(payload.get("teamId") or payload.get("team_id") or "")
        channel_id = str(payload.get("channelId") or payload.get("channel_id") or "")
        message_id = str(payload.get("messageId") or payload.get("id") or "")
        if not team_id or not channel_id or not message_id:
            return SyncResult()
        token = await acquire_graph_token_for_instance(self.instance)
        graph = GraphClient(token=token)
        result = SyncResult()
        indexed = await self._index_thread(
            graph=graph,
            team_id=team_id,
            channel_id=channel_id,
            root_message_id=message_id,
            seen_at=utc_now_naive(),
        )
        result.items_synced = indexed
        return result

    async def _sync_channel_threads(
        self,
        *,
        graph: GraphClient,
        team_id: str,
        channel_id: str,
        since: str | None,
        seen_at: datetime,
    ) -> tuple[int, str | None]:
        count = 0
        latest: str | None = since
        params = {"$top": "50"}
        async for message in graph.paginate(
            f"/teams/{team_id}/channels/{channel_id}/messages",
            params=params,
        ):
            modified = str(message.get("lastModifiedDateTime") or message.get("createdDateTime") or "")
            if since and modified and modified <= since:
                continue
            root_id = str(message.get("id") or "")
            if not root_id:
                continue
            indexed = await self._index_thread(
                graph=graph,
                team_id=team_id,
                channel_id=channel_id,
                root_message_id=root_id,
                seen_at=seen_at,
            )
            count += indexed
            if modified and (latest is None or modified > latest):
                latest = modified
        return count, latest

    async def _index_thread(
        self,
        *,
        graph: GraphClient,
        team_id: str,
        channel_id: str,
        root_message_id: str,
        seen_at: datetime,
    ) -> int:
        root = await graph.get_json(f"/teams/{team_id}/channels/{channel_id}/messages/{root_message_id}")
        if root.get("deletedDateTime"):
            source_name = f"{team_id}/{channel_id}/{root_message_id}"
            await asyncio.to_thread(
                delete_chunks_by_source,
                tenant_id=self.tenant_id,
                project_id=self.project_id,
                source_name=source_name,
                source_type="teams_thread",
            )
            await asyncio.to_thread(
                purge_item,
                connector_instance_id=self.instance.id,
                source_name=source_name,
                source_type="teams_thread",
            )
            return 0

        replies_payload = await graph.get_json(
            f"/teams/{team_id}/channels/{channel_id}/messages/{root_message_id}/replies"
        )
        replies = list(replies_payload.get("value", []))
        text = _normalize_thread_text(root, replies)
        if not text.strip():
            return 0

        source_name = f"{team_id}/{channel_id}/{root_message_id}"
        source_type = "teams_thread"
        content_hash = compute_hash(text)
        existing_hash = await asyncio.to_thread(
            get_item_hash,
            connector_instance_id=self.instance.id,
            source_name=source_name,
            source_type=source_type,
        )
        updated_at = _parse_datetime(root.get("lastModifiedDateTime") or root.get("createdDateTime"))
        if existing_hash == content_hash:
            await asyncio.to_thread(
                touch_item,
                connector_instance_id=self.instance.id,
                source_name=source_name,
                source_type=source_type,
                seen_at=seen_at,
                external_updated_at=updated_at,
            )
            return 0

        web_url = str((root.get("webUrl") or ""))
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
                    "team_id": team_id,
                    "channel_id": channel_id,
                    "participants": _participants(root, replies),
                },
            ),
        )
        await asyncio.to_thread(
            record_item,
            connector_instance_id=self.instance.id,
            source_name=source_name,
            source_type=source_type,
            content_hash=content_hash,
            external_updated_at=updated_at,
            seen_at=seen_at,
        )
        return 1 if indexed else 0


def _message_body(message: dict[str, Any]) -> str:
    body = message.get("body") or {}
    return str(body.get("content") or "").strip()


def _normalize_thread_text(root: dict[str, Any], replies: list[dict[str, Any]]) -> str:
    lines = [f"Subject: {_message_body(root)}"]
    for reply in replies:
        author = str(((reply.get("from") or {}).get("user") or {}).get("displayName") or "unknown")
        lines.append(f"{author}: {_message_body(reply)}")
    distilled = _distill_thread("\n".join(lines))
    return f"{distilled}\n\n---\nRaw transcript:\n" + "\n".join(lines)


def _distill_thread(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    question = lines[0] if lines else "Teams thread"
    summary = " ".join(lines[:3])[:500]
    resolution = lines[-1][:300] if len(lines) > 1 else ""
    return "\n".join(
        [
            f"Question: {question}",
            f"Summary: {summary}",
            f"Resolution: {resolution}",
        ]
    )


def _participants(root: dict[str, Any], replies: list[dict[str, Any]]) -> list[str]:
    names: set[str] = set()
    for message in [root, *replies]:
        name = str(((message.get("from") or {}).get("user") or {}).get("displayName") or "")
        if name:
            names.add(name)
    return sorted(names)


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)
    except ValueError:
        return None
