"""Jira webhook handler.

Full and scheduled Jira syncs run through ``app.connectors.native.jira.JiraConnector`` on the
connector framework. This syncer indexes ``jira:issue_created`` and ``jira:issue_updated``
webhooks immediately. It records the same source identity the poll uses and does not move the
poll cursor, so a later poll still covers any issues the webhook did not see.
"""

from __future__ import annotations

from typing import Any

from app.connectors.delta import compute_hash, record_item
from app.connectors.native.jira import _extract_adf_text, issue_to_document
from app.connectors.syncers.base import BaseSyncer, SyncResult

_INDEX_EVENTS = frozenset({"jira:issue_created", "jira:issue_updated"})


def _comments_text(payload: dict[str, Any]) -> str:
    comment = payload.get("comment") or {}
    body = comment.get("body") if isinstance(comment, dict) else None
    if isinstance(body, str):
        return body
    if isinstance(body, dict):
        content = body.get("content")
        if isinstance(content, list):
            return _extract_adf_text(content)
    return ""


class JiraSyncer(BaseSyncer):
    async def sync(self) -> SyncResult:
        raise RuntimeError("Jira full sync runs on the connector framework (JiraConnector)")

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        result = SyncResult()
        if (event_type or "").strip() not in _INDEX_EVENTS:
            return result

        issue = payload.get("issue") or {}
        fields = issue.get("fields") or {}
        project_key = str((fields.get("project") or {}).get("key") or "").strip()
        issue_key = str(issue.get("key") or "").strip()
        if not project_key or not issue_key:
            result.errors.append("jira webhook missing project or issue key")
            return result

        configured = [str(item).strip() for item in (self.config.get("projects") or []) if str(item).strip()]
        if configured and project_key not in configured:
            return result

        base_url = str(self.config.get("base_url") or "").strip().rstrip("/")
        document = issue_to_document(
            issue,
            project_key=project_key,
            base_url=base_url,
            comments_text=_comments_text(payload),
        )
        indexed = await self._ingest_text(
            document.text,
            document.source_name,
            document.source_type,
            document.source_url,
            extra_metadata=document.metadata,
            source_updated_at=document.updated_at,
        )
        if indexed <= 0:
            result.errors.append(f"jira webhook indexed no chunks for {document.source_name}")
            return result

        record_item(
            connector_instance_id=self.instance.id,
            source_name=document.source_name,
            source_type=document.source_type,
            content_hash=compute_hash(document.text),
            external_updated_at=document.updated_at,
        )
        result.items_synced += indexed
        return result
