"""Jira connector syncer.

Fetches issues via Jira REST API search (JQL). Ingestes summary, description, and comments.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.logging import get_logger

logger = get_logger(__name__)


class JiraSyncer(BaseSyncer):
    def _base_url(self) -> str:
        url = (self.config.get("base_url") or "").rstrip("/")
        if not url:
            raise ValueError("Jira base_url not configured (e.g. https://your-domain.atlassian.net)")
        return url

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    async def sync(self) -> SyncResult:
        projects = self.config.get("projects", [])
        if not projects:
            self._report_progress("No projects configured", 0)
            return SyncResult()

        base_url = self._base_url()
        async with httpx.AsyncClient(timeout=60) as client:

            async def sync_project(
                project_key: str, updated_since: datetime | None, seen_at: datetime
            ) -> tuple[int, datetime | None]:
                return await self._sync_project(
                    client=client,
                    base_url=base_url,
                    project_key=project_key,
                    updated_since=updated_since,
                    seen_at=seen_at,
                )

            return await self._run_scoped_delta_sync(
                scopes=[str(project) for project in projects],
                source_type="jira_issue",
                scope_label="project",
                sync_scope=sync_project,
            )

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        result = SyncResult()
        return result

    async def _sync_project(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        project_key: str,
        updated_since: datetime | None,
        seen_at: datetime,
    ) -> tuple[int, datetime | None]:
        count = 0
        start_at = 0
        max_results = 50
        max_updated_at = updated_since

        while True:
            jql = self._build_jql(project_key, updated_since)
            resp = await client.post(
                f"{base_url}/rest/api/3/search",
                headers=self._headers(),
                json={
                    "jql": jql,
                    "startAt": start_at,
                    "maxResults": max_results,
                    "fields": ["summary", "description", "status", "assignee", "created", "updated"],
                },
            )
            if resp.status_code != 200:
                resp.raise_for_status()
            data = resp.json()
            issues = data.get("issues", [])
            total_fetched = data.get("total", 0)

            for issue in issues:
                key = issue.get("key", "")
                fields = issue.get("fields", {})
                summary = fields.get("summary", "No summary")
                description = fields.get("description", {})
                desc_text = ""
                if isinstance(description, dict):
                    desc_text = description.get("content", [])
                    if isinstance(desc_text, list):
                        desc_text = _extract_adf_text(desc_text)
                    else:
                        desc_text = str(desc_text)
                elif isinstance(description, str):
                    desc_text = description

                status = (fields.get("status") or {}).get("name", "")
                assignee_obj = fields.get("assignee") or {}
                assignee = assignee_obj.get("displayName", "") if isinstance(assignee_obj, dict) else ""
                assignee_id = assignee_obj.get("accountId", "") if isinstance(assignee_obj, dict) else ""
                updated_at = _parse_jira_datetime(fields.get("updated"))
                if updated_at and (max_updated_at is None or updated_at > max_updated_at):
                    max_updated_at = updated_at

                comments_text = await self._fetch_comments(client, base_url, key)

                doc = f"# {key}: {summary}\n\n**Status:** {status}\n**Assignee:** {assignee}\n\n{desc_text}"
                if comments_text:
                    doc += f"\n\n## Comments\n\n{comments_text}"

                source_url = f"{base_url}/browse/{key}"
                n = await self._ingest_if_changed(
                    text=doc,
                    source_name=f"{project_key}/{key}",
                    source_type="jira_issue",
                    source_url=source_url,
                    extra_metadata={
                        "project": project_key,
                        "issue_key": key,
                        "status": status,
                        "assignee": assignee,
                        "assignee_id": assignee_id,
                        "assignee_login": assignee,
                        "actor_id": assignee_id,
                        "actor_login": assignee,
                    },
                    external_updated_at=updated_at,
                    seen_at=seen_at,
                )
                count += n

            if start_at + len(issues) >= total_fetched:
                break
            start_at += max_results

        logger.info("jira_project_synced", project_key=project_key, count=count)
        return count, max_updated_at

    def _build_jql(self, project_key: str, updated_since: datetime | None) -> str:
        clauses = [f'project = "{project_key}"']
        if updated_since:
            clauses.append(f'updated >= "{updated_since.strftime("%Y/%m/%d %H:%M")}"')
        return " AND ".join(clauses) + " ORDER BY updated ASC"

    async def _fetch_comments(
        self, client: httpx.AsyncClient, base_url: str, issue_key: str
    ) -> str:
        resp = await client.get(
            f"{base_url}/rest/api/3/issue/{issue_key}/comment",
            headers=self._headers(),
        )
        if resp.status_code != 200:
            # Fail the project rather than re-ingest the issue without its comments.
            resp.raise_for_status()
            raise RuntimeError(f"Jira comment fetch for {issue_key} returned {resp.status_code}")
        data = resp.json()
        comments = data.get("comments", [])
        parts: list[str] = []
        for c in comments:
            author = (c.get("author") or {}).get("displayName", "unknown")
            body = c.get("body", {})
            if isinstance(body, dict):
                text = _extract_adf_text(body.get("content", []))
            else:
                text = str(body)
            if text:
                parts.append(f"**{author}**: {text}")
        return "\n\n".join(parts)


def _extract_adf_text(content: list) -> str:
    """Extract plain text from Atlassian Document Format (ADF) content."""
    if not content:
        return ""
    parts: list[str] = []
    for node in content:
        if node.get("type") == "text":
            parts.append(node.get("text", ""))
        elif "content" in node:
            parts.append(_extract_adf_text(node["content"]))
    return " ".join(parts).strip()


def _parse_jira_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return datetime.strptime(value, fmt).astimezone(UTC).replace(tzinfo=None)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)
    except ValueError:
        return None
