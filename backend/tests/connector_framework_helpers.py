"""Shared fakes for connector framework tests (CF-*)."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.connectors.crypto import encrypt_auth_data
from app.connectors.framework.interfaces import CheckpointedConnector, ConnectorItem
from app.connectors.framework.models import (
    CheckpointDone,
    ConnectorCheckpoint,
    ConnectorDocument,
    ConnectorFailure,
)
from app.models.db import ConnectorInstance

JIRA_BASE = "https://example.atlassian.net"


def make_instance(
    db: Session,
    *,
    connector_id: str = "jira",
    config: dict[str, Any] | None = None,
    tenant_id: int = 1,
    project_id: int | None = 1,
    status: str = "active",
) -> ConnectorInstance:
    inst = ConnectorInstance(
        tenant_id=tenant_id,
        project_id=project_id,
        connector_id=connector_id,
        display_name=connector_id,
        status=status,
        auth_data_encrypted=encrypt_auth_data({"access_token": "token"}),
        config_json=json.dumps(config if config is not None else {"base_url": JIRA_BASE, "projects": ["ALPHA"]}),
    )
    db.add(inst)
    db.commit()
    db.refresh(inst)
    return inst


def doc(name: str, text: str | None = None, *, source_type: str = "jira_issue", ledger: bool = True) -> ConnectorDocument:
    return ConnectorDocument(
        source_name=name,
        source_type=source_type,
        text=f"text for {name}" if text is None else text,
        ledger=ledger,
    )


class PagedCheckpoint(ConnectorCheckpoint):
    page: int = 0


class PagedConnector(CheckpointedConnector[PagedCheckpoint]):
    """Serves one page of items per call; can crash on a chosen page once."""

    checkpoint_model = PagedCheckpoint

    def __init__(self, pages: list[list[ConnectorDocument | ConnectorFailure]], crash_on_page: int | None = None) -> None:
        super().__init__()
        self.pages = pages
        self.crash_on_page = crash_on_page
        self.calls: list[int] = []
        self.windows: list[tuple[datetime | None, datetime]] = []

    async def load_from_checkpoint(
        self, start: datetime | None, end: datetime, checkpoint: PagedCheckpoint
    ) -> AsyncIterator[ConnectorItem]:
        self.calls.append(checkpoint.page)
        self.windows.append((start, end))
        if self.crash_on_page == checkpoint.page:
            self.crash_on_page = None
            raise RuntimeError("provider timeout")
        for item in self.pages[checkpoint.page]:
            yield item
        next_page = checkpoint.page + 1
        yield CheckpointDone(PagedCheckpoint(page=next_page, has_more=next_page < len(self.pages)))


def _jira_time(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%S.000+0000")


class FakeJira:
    """In-memory Jira REST API that honours JQL project/updated filters and startAt paging."""

    def __init__(self, projects: dict[str, dict[str, datetime]]) -> None:
        self.projects = projects
        self.searches: list[dict[str, Any]] = []
        self.search_status: dict[str, int] = {}
        self.fail_search_once_at: tuple[str, int] | None = None
        self.comment_status: dict[str, int] = {}
        self.comment_calls: list[str] = []
        # Keys left out of key-only listings while still live (simulates a page shift).
        self.hidden_from_listing: set[str] = set()
        self.issue_lookups: list[str] = []

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/rest/api/3/search"):
            return self._search(json.loads(request.content))
        match = re.search(r"/rest/api/3/issue/([^/]+)/comment$", path)
        if match:
            key = match.group(1)
            self.comment_calls.append(key)
            status = self.comment_status.get(key, 200)
            if status != 200:
                return httpx.Response(status, json={"errorMessages": ["boom"]})
            return httpx.Response(
                200,
                json={"comments": [{"author": {"displayName": "Ana"}, "body": f"comment on {key}"}]},
            )
        match = re.search(r"/rest/api/3/issue/([^/]+)$", path)
        if match:
            key = match.group(1)
            self.issue_lookups.append(key)
            for project, issues in self.projects.items():
                if key in issues:
                    return httpx.Response(200, json={"key": key, "fields": {"project": {"key": project}}})
            return httpx.Response(404, json={"errorMessages": ["Issue does not exist"]})
        return httpx.Response(404, json={})

    def _search(self, body: dict[str, Any]) -> httpx.Response:
        jql = body["jql"]
        project = re.search(r'project = "([^"]+)"', jql).group(1)
        since_match = re.search(r'updated >= "([^"]+)"', jql)
        until_match = re.search(r'updated <= "([^"]+)"', jql)
        since = datetime.strptime(since_match.group(1), "%Y/%m/%d %H:%M") if since_match else None
        until = datetime.strptime(until_match.group(1), "%Y/%m/%d %H:%M") if until_match else None
        start_at = int(body.get("startAt", 0))
        self.searches.append(
            {
                "project": project,
                "since": since_match.group(1) if since_match else None,
                "start_at": start_at,
                "fields": body.get("fields"),
            }
        )
        if self.fail_search_once_at == (project, start_at):
            self.fail_search_once_at = None
            return httpx.Response(503, json={"errorMessages": ["unavailable"]})
        status = self.search_status.get(project)
        if status:
            return httpx.Response(status, json={"errorMessages": [f"project {project} failed"]})

        key_only = body.get("fields") == ["key"]
        items = [
            (updated, key)
            for key, updated in self.projects.get(project, {}).items()
            if (since is None or updated >= since)
            and (until is None or updated <= until)
            and not (key_only and key in self.hidden_from_listing)
        ]
        items.sort()
        max_results = int(body.get("maxResults", 50))
        page = items[start_at : start_at + max_results]
        issues = [
            {
                "key": key,
                "fields": {
                    "summary": f"Issue {key}",
                    "description": f"Revision {_jira_time(updated)}",
                    "status": {"name": "Open"},
                    "assignee": None,
                    "updated": _jira_time(updated),
                },
            }
            for updated, key in page
        ]
        return httpx.Response(200, json={"issues": issues, "total": len(items)})
