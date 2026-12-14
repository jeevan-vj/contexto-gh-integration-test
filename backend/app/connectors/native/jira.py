"""Native Jira connector (CF-1).

One ``load_from_checkpoint`` call fetches one search page of one project. The checkpoint keeps
the remaining projects, the page offset, each project's ``since`` snapshot, the newest
``updated`` seen, and the earliest ``updated`` of issues that failed. Rules (EKR-004):

- Each project syncs from its own cursor. A project with an unresolved entity failure syncs
  from ``min(cursor, failed window start)``.
- A project that returns 400/404 becomes an entity failure and keeps its previous cursor.
- An issue whose comments fail becomes a document failure; the project cursor stops at that
  issue's ``updated`` time so the next run fetches it again.
- 401/403 fail the attempt permanently.
- Deletes come only from pruning against a slim key listing of every configured project.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pydantic import Field

from app.config import get_settings
from app.connectors.crypto import decrypt_auth_data
from app.connectors.delta import build_scoped_sync_payload, get_scoped_sync_state
from app.connectors.framework.interfaces import CheckpointedConnector, ConnectorItem, SlimConnector
from app.connectors.framework.models import (
    CheckpointDone,
    ConnectorCheckpoint,
    ConnectorDocument,
    ConnectorFailure,
    SlimDocument,
)
from app.connectors.rate_limit import SourceApiLimiter, get_api_limiter, parse_retry_after
from app.connectors.sync_lock import PermanentSyncError
from app.logging import get_logger
from app.models.db import ConnectorInstance

logger = get_logger(__name__)

JIRA_SOURCE_TYPE = "jira_issue"
CONTENT_FIELDS = ["summary", "description", "status", "assignee", "created", "updated"]
DEFAULT_PAGE_SIZE = 50
SLIM_PAGE_SIZE = 100
JQL_TIME_FORMAT = "%Y/%m/%d %H:%M"
REQUEST_TIMEOUT_SECONDS = 60
MAX_RATE_LIMIT_RETRIES = 3


class JiraCommentError(Exception):
    pass


class JiraCheckpoint(ConnectorCheckpoint):
    initialized: bool = False
    projects_remaining: list[str] = Field(default_factory=list)
    start_at: int = 0
    since: dict[str, datetime | None] = Field(default_factory=dict)
    newest: dict[str, datetime] = Field(default_factory=dict)
    doc_floor: dict[str, datetime] = Field(default_factory=dict)
    failed_projects: list[str] = Field(default_factory=list)


def build_jql(project_key: str, since: datetime | None, until: datetime | None, *, order_by: str) -> str:
    clauses = [f'project = "{project_key}"']
    if since is not None:
        clauses.append(f'updated >= "{since.strftime(JQL_TIME_FORMAT)}"')
    if until is not None:
        clauses.append(f'updated <= "{_ceil_minute(until).strftime(JQL_TIME_FORMAT)}"')
    return " AND ".join(clauses) + f" ORDER BY {order_by}"


def _ceil_minute(value: datetime) -> datetime:
    floored = value.replace(second=0, microsecond=0)
    return floored if floored == value else floored + timedelta(minutes=1)


def issue_to_document(
    issue: dict[str, Any], *, project_key: str, base_url: str, comments_text: str
) -> ConnectorDocument:
    key = issue.get("key", "")
    fields = issue.get("fields") or {}
    summary = fields.get("summary") or "No summary"
    description = fields.get("description")
    if isinstance(description, dict):
        content = description.get("content", [])
        desc_text = _extract_adf_text(content) if isinstance(content, list) else str(content)
    elif isinstance(description, str):
        desc_text = description
    else:
        desc_text = ""

    status = (fields.get("status") or {}).get("name", "")
    assignee_obj = fields.get("assignee") or {}
    assignee = assignee_obj.get("displayName", "") if isinstance(assignee_obj, dict) else ""
    assignee_id = assignee_obj.get("accountId", "") if isinstance(assignee_obj, dict) else ""

    text = f"# {key}: {summary}\n\n**Status:** {status}\n**Assignee:** {assignee}\n\n{desc_text}"
    if comments_text:
        text += f"\n\n## Comments\n\n{comments_text}"

    return ConnectorDocument(
        source_name=f"{project_key}/{key}",
        source_type=JIRA_SOURCE_TYPE,
        text=text,
        source_url=f"{base_url}/browse/{key}",
        updated_at=parse_jira_datetime(fields.get("updated")),
        metadata={
            "project": project_key,
            "issue_key": key,
            "status": status,
            "assignee": assignee,
            "assignee_id": assignee_id,
            "assignee_login": assignee,
            "actor_id": assignee_id,
            "actor_login": assignee,
        },
    )


class JiraConnector(CheckpointedConnector[JiraCheckpoint], SlimConnector):
    checkpoint_model = JiraCheckpoint
    slim_source_types = frozenset({JIRA_SOURCE_TYPE})

    def __init__(
        self,
        instance: ConnectorInstance,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        page_size: int = DEFAULT_PAGE_SIZE,
        limiter: SourceApiLimiter | None = None,
    ) -> None:
        super().__init__()
        self.instance = instance
        self.transport = transport
        self.page_size = page_size
        self.limiter = limiter or get_api_limiter()

    def _projects(self) -> list[str]:
        projects: list[str] = []
        for raw in self.instance.config.get("projects") or []:
            project = str(raw).strip()
            if project and project not in projects:
                projects.append(project)
        return projects

    def _base_url(self) -> str:
        url = str(self.instance.config.get("base_url") or "").rstrip("/")
        if not url:
            raise PermanentSyncError("Jira base_url not configured (e.g. https://your-domain.atlassian.net)")
        return url

    def _headers(self) -> dict[str, str]:
        token = decrypt_auth_data(self.instance.auth_data_encrypted).get("access_token", "")
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS, transport=self.transport)

    async def _send(self, client: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """One Jira call drawn from the site's shared budget; a 429 pauses every worker on the site."""
        key = f"jira:{self._base_url()}"
        per_second = get_settings().connector_jira_requests_per_second
        for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
            await self.limiter.acquire(key, per_second=per_second)
            resp = await client.request(method, url, headers=self._headers(), **kwargs)
            if resp.status_code != 429 or attempt == MAX_RATE_LIMIT_RETRIES:
                return resp
            await self.limiter.report_retry_after(key, parse_retry_after(resp.headers.get("Retry-After")))
        return resp

    def _initial_checkpoint(self) -> JiraCheckpoint:
        state = get_scoped_sync_state(self.instance)
        projects = self._projects()
        since: dict[str, datetime | None] = {}
        for project in projects:
            cursor = state.scope_cursors.get(project)
            entity = f"project:{project}"
            if entity in self.entity_backfill:
                backfill = self.entity_backfill[entity]
                cursor = None if cursor is None or backfill is None else min(cursor, backfill)
            since[project] = cursor
        return JiraCheckpoint(initialized=True, projects_remaining=projects, since=since)

    def _cursor_payload(self, checkpoint: JiraCheckpoint) -> str:
        state = get_scoped_sync_state(self.instance)
        cursors: dict[str, datetime] = {}
        for project in self._projects():
            existing = state.scope_cursors.get(project)
            if project in checkpoint.failed_projects:
                if existing is not None:
                    cursors[project] = existing
                continue
            known = [value for value in (checkpoint.newest.get(project), existing) if value is not None]
            candidate = max(known) if known else checkpoint.since.get(project)
            floor = checkpoint.doc_floor.get(project)
            if floor is not None and (candidate is None or floor < candidate):
                candidate = floor
            if candidate is not None:
                cursors[project] = candidate
        return build_scoped_sync_payload(scope_cursors=cursors, last_full_snapshot_at=state.last_full_snapshot_at)

    def _finish_project(self, checkpoint: JiraCheckpoint, *, failed: bool) -> JiraCheckpoint:
        project = checkpoint.projects_remaining[0]
        remaining = checkpoint.projects_remaining[1:]
        failed_projects = [*checkpoint.failed_projects, project] if failed else checkpoint.failed_projects
        next_checkpoint = checkpoint.model_copy(
            update={
                "projects_remaining": remaining,
                "start_at": 0,
                "failed_projects": failed_projects,
                "has_more": bool(remaining),
            }
        )
        if not remaining:
            self.pending_cursor = self._cursor_payload(next_checkpoint)
        return next_checkpoint

    async def load_from_checkpoint(
        self, start: datetime | None, end: datetime, checkpoint: JiraCheckpoint
    ) -> AsyncIterator[ConnectorItem]:
        base_url = self._base_url()
        if not checkpoint.initialized:
            checkpoint = self._initial_checkpoint()
        if not checkpoint.projects_remaining:
            self.pending_cursor = self._cursor_payload(checkpoint)
            yield CheckpointDone(checkpoint.model_copy(update={"has_more": False}))
            return

        project = checkpoint.projects_remaining[0]
        since = checkpoint.since.get(project)
        self.report_progress(f"Syncing Jira project {project} (from issue {checkpoint.start_at})...")
        async with self._client() as client:
            resp = await self._send(
                client,
                "POST",
                f"{base_url}/rest/api/3/search",
                json={
                    "jql": build_jql(project, since, end, order_by="updated ASC, key ASC"),
                    "startAt": checkpoint.start_at,
                    "maxResults": self.page_size,
                    "fields": CONTENT_FIELDS,
                },
            )
            if resp.status_code in (401, 403):
                raise PermanentSyncError(f"Jira returned {resp.status_code} for project {project}")
            if resp.status_code in (400, 404):
                logger.warning("jira_project_unavailable", project_key=project, status_code=resp.status_code)
                yield ConnectorFailure(
                    entity_id=f"project:{project}",
                    message=f"Jira project {project} returned {resp.status_code}",
                )
                yield CheckpointDone(self._finish_project(checkpoint, failed=True))
                return
            resp.raise_for_status()
            data = resp.json()
            issues = data.get("issues") or []
            total = int(data.get("total") or 0)

            newest = checkpoint.newest.get(project)
            floor = checkpoint.doc_floor.get(project)
            for issue in issues:
                key = issue.get("key", "")
                updated = parse_jira_datetime((issue.get("fields") or {}).get("updated"))
                if updated is not None and (newest is None or updated > newest):
                    newest = updated
                try:
                    comments_text = await self._fetch_comments(client, base_url, key)
                except JiraCommentError as exc:
                    yield ConnectorFailure(source_name=f"{project}/{key}", message=str(exc))
                    if updated is not None and (floor is None or updated < floor):
                        floor = updated
                    continue
                yield issue_to_document(issue, project_key=project, base_url=base_url, comments_text=comments_text)

        updates: dict[str, Any] = {}
        if newest is not None:
            updates["newest"] = {**checkpoint.newest, project: newest}
        if floor is not None:
            updates["doc_floor"] = {**checkpoint.doc_floor, project: floor}
        checkpoint = checkpoint.model_copy(update=updates)

        next_start = checkpoint.start_at + len(issues)
        if issues and next_start < total:
            yield CheckpointDone(checkpoint.model_copy(update={"start_at": next_start, "has_more": True}))
            return
        logger.info("jira_project_synced", project_key=project, issues=next_start)
        yield CheckpointDone(self._finish_project(checkpoint, failed=False))

    async def list_slim_documents(self) -> AsyncIterator[list[SlimDocument]]:
        base_url = self._base_url()
        async with self._client() as client:
            for project in self._projects():
                start_at = 0
                while True:
                    resp = await self._send(
                        client,
                        "POST",
                        f"{base_url}/rest/api/3/search",
                        json={
                            "jql": build_jql(project, None, None, order_by="key ASC"),
                            "startAt": start_at,
                            "maxResults": SLIM_PAGE_SIZE,
                            "fields": ["key"],
                        },
                    )
                    if resp.status_code != 200:
                        raise RuntimeError(f"Jira key listing for project {project} returned {resp.status_code}")
                    data = resp.json()
                    issues = data.get("issues") or []
                    if issues:
                        yield [
                            SlimDocument(source_name=f"{project}/{issue.get('key', '')}", source_type=JIRA_SOURCE_TYPE)
                            for issue in issues
                        ]
                    start_at += len(issues)
                    if not issues or start_at >= int(data.get("total") or 0):
                        break

    async def confirm_missing(self, candidates: list[SlimDocument]) -> set[str]:
        """Rows of removed projects are gone; others are gone only when Jira returns 404 for the key."""
        projects = set(self._projects())
        missing: set[str] = set()
        to_check: list[tuple[str, str]] = []
        for candidate in candidates:
            project, _, key = candidate.source_name.partition("/")
            if project not in projects or not key:
                missing.add(candidate.source_name)
            else:
                to_check.append((candidate.source_name, key))
        if not to_check:
            return missing

        base_url = self._base_url()
        async with self._client() as client:
            for source_name, key in to_check:
                resp = await self._send(client, "GET", f"{base_url}/rest/api/3/issue/{key}", params={"fields": "key"})
                if resp.status_code == 404:
                    missing.add(source_name)
                elif resp.status_code != 200:
                    logger.warning("jira_prune_lookup_inconclusive", issue_key=key, status_code=resp.status_code)
        return missing

    async def _fetch_comments(self, client: httpx.AsyncClient, base_url: str, issue_key: str) -> str:
        resp = await self._send(client, "GET", f"{base_url}/rest/api/3/issue/{issue_key}/comment")
        if resp.status_code != 200:
            raise JiraCommentError(f"Jira comment fetch for {issue_key} returned {resp.status_code}")
        parts: list[str] = []
        for comment in resp.json().get("comments", []):
            author = (comment.get("author") or {}).get("displayName", "unknown")
            body = comment.get("body", {})
            text = _extract_adf_text(body.get("content", [])) if isinstance(body, dict) else str(body)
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


def parse_jira_datetime(value: str | None) -> datetime | None:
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
