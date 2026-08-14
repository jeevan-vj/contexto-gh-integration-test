"""Slack connector syncer.

Fetches channel messages and thread replies via conversations.history and
conversations.replies APIs.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.logging import get_logger

logger = get_logger(__name__)

SLACK_API = "https://slack.com/api"


def _slack_ts_to_datetime(ts: str) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(ts), tz=UTC)
    except (TypeError, ValueError):
        return None


class SlackSyncer(BaseSyncer):
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    async def sync(self) -> SyncResult:
        channels = self.config.get("channels", [])
        if not channels:
            self._report_progress("No channels configured", 0)
            return SyncResult()

        result = SyncResult()
        total = len(channels)

        async with httpx.AsyncClient(timeout=30) as client:
            for idx, channel_id in enumerate(channels, 1):
                try:
                    channel_name = await self._get_channel_name(client, channel_id)
                    self._report_progress(
                        f"Syncing #{channel_name or channel_id} ({idx}/{total})...",
                        result.items_synced,
                    )
                    n = await self._sync_channel(client, channel_id, channel_name)
                    result.items_synced += n
                except Exception as exc:
                    msg = f"{channel_id}: {exc}"
                    logger.exception("slack_sync_channel_error", channel_id=channel_id)
                    result.errors.append(msg)
                    self._report_progress(f"Error on {channel_id}: {str(exc)[:80]}", result.items_synced)

        self._report_progress("Sync complete", result.items_synced)
        return result

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        result = SyncResult()
        # Slack Events API webhook not implemented yet; full sync only
        return result

    async def _get_channel_name(self, client: httpx.AsyncClient, channel_id: str) -> str | None:
        resp = await client.get(
            f"{SLACK_API}/conversations.info",
            headers=self._headers(),
            params={"channel": channel_id},
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not data.get("ok"):
            return None
        return data.get("channel", {}).get("name", "")

    async def _get_permalink(self, client: httpx.AsyncClient, channel_id: str, ts: str) -> str:
        resp = await client.get(
            f"{SLACK_API}/chat.getPermalink",
            headers=self._headers(),
            params={"channel": channel_id, "message_ts": ts},
        )
        if resp.status_code == 200:
            data = resp.json()
            if data.get("ok") and data.get("permalink"):
                return str(data["permalink"])
        return f"https://app.slack.com/archives/{channel_id}/p{ts.replace('.', '')}"

    async def _sync_channel(
        self, client: httpx.AsyncClient, channel_id: str, channel_name: str | None
    ) -> int:
        display = channel_name or channel_id
        count = 0
        cursor = None

        while True:
            params: dict[str, str | int] = {"channel": channel_id, "limit": 100}
            if cursor:
                params["cursor"] = cursor

            resp = await client.get(
                f"{SLACK_API}/conversations.history",
                headers=self._headers(),
                params=params,
            )
            if resp.status_code != 200:
                resp.raise_for_status()
            data = resp.json()
            if not data.get("ok"):
                raise ValueError(data.get("error", "Slack API error"))

            messages = data.get("messages", [])
            for msg in messages:
                if msg.get("type") != "message" or msg.get("subtype") == "channel_join":
                    continue
                text = msg.get("text", "")
                if not text or not text.strip():
                    continue
                ts = msg.get("ts", "")
                user_id = msg.get("user", "unknown")
                thread_ts = msg.get("thread_ts") or ts
                thread_text = ""

                # Always fetch replies for the canonical thread root.
                if thread_ts:
                    replies = await self._fetch_replies(client, channel_id, thread_ts)
                    thread_text = "\n\n".join(replies)

                full_text = text
                if thread_text:
                    full_text += f"\n\n## Thread replies\n\n{thread_text}"

                source_url = await self._get_permalink(client, channel_id, ts)
                updated_at = _slack_ts_to_datetime(ts)
                n = await self._ingest_text(
                    text=full_text,
                    source_name=f"slack/{channel_id}/{thread_ts}",
                    source_type="slack_message",
                    source_url=source_url,
                    extra_metadata={
                        "channel_id": channel_id,
                        "channel_name": display,
                        "ts": ts,
                        "thread_ts": thread_ts,
                        "user": user_id,
                        "actor_id": user_id,
                        "actor_login": user_id,
                    },
                    source_updated_at=updated_at,
                )
                count += n

            meta = data.get("response_metadata", {})
            cursor = meta.get("next_cursor")
            if not cursor:
                break

        logger.info("slack_channel_synced", channel_id=channel_id, count=count)
        return count

    async def _fetch_replies(
        self, client: httpx.AsyncClient, channel_id: str, thread_ts: str
    ) -> list[str]:
        replies: list[str] = []
        cursor = None
        while True:
            params: dict[str, str | int] = {
                "channel": channel_id,
                "ts": thread_ts,
                "limit": 100,
            }
            if cursor:
                params["cursor"] = cursor
            resp = await client.get(
                f"{SLACK_API}/conversations.replies",
                headers=self._headers(),
                params=params,
            )
            if resp.status_code != 200:
                break
            data = resp.json()
            if not data.get("ok"):
                break
            for msg in data.get("messages", []):
                if msg.get("ts") != thread_ts:
                    text = msg.get("text", "")
                    if text:
                        user = msg.get("user", "unknown")
                        replies.append(f"**{user}**: {text}")
            meta = data.get("response_metadata", {})
            cursor = meta.get("next_cursor")
            if not cursor:
                break
        return replies
