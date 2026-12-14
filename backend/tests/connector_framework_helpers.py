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
    """In-memory Jira REST API that honours JQL project/updated filters and nextPageToken paging."""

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
        if path.endswith("/rest/api/3/search/jql"):
            return self._search(json.loads(request.content))
        if path.endswith("/rest/api/3/search"):
            return httpx.Response(410, json={"errorMessages": ["Use /rest/api/3/search/jql"]})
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
        token = body.get("nextPageToken")
        start_at = int(token.removeprefix("tok-")) if token else 0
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
        payload: dict[str, Any] = {"issues": issues, "isLast": start_at + max_results >= len(items)}
        if not payload["isLast"]:
            payload["nextPageToken"] = f"tok-{start_at + max_results}"
        return httpx.Response(200, json=payload)


CONFLUENCE_BASE = "https://example.atlassian.net/wiki"


def _cql_value(cql: str, pattern: str) -> str | None:
    match = re.search(pattern, cql)
    return match.group(1) if match else None


class FakeConfluence:
    """In-memory Confluence CQL content search with cursor links and per-page lookups."""

    def __init__(self, spaces: dict[str, dict[str, datetime]]) -> None:
        self.spaces = spaces
        self.searches: list[dict[str, Any]] = []
        self.search_status: dict[str, int] = {}
        self.fail_search_once_at: tuple[str, int] | None = None
        self.hidden_from_listing: set[str] = set()
        self.page_lookups: list[str] = []
        self.lookup_status: dict[str, int] = {}
        # page_id -> space key it moved to (lookup reports the new space).
        self.moved: dict[str, str] = {}
        self.next_link_override: str | None = None
        self.hosts: list[str] = []

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.hosts.append(request.url.host)
        path = request.url.path
        if path.endswith("/rest/api/content/search"):
            return self._search(request)
        match = re.search(r"/rest/api/content/([^/]+)$", path)
        if match:
            page_id = match.group(1)
            self.page_lookups.append(page_id)
            status = self.lookup_status.get(page_id)
            if status:
                return httpx.Response(status, json={})
            if page_id in self.moved:
                return httpx.Response(200, json={"id": page_id, "status": "current", "space": {"key": self.moved[page_id]}})
            for space, pages in self.spaces.items():
                if page_id in pages:
                    return httpx.Response(200, json={"id": page_id, "status": "current", "space": {"key": space}})
            return httpx.Response(404, json={"message": "No content found"})
        return httpx.Response(404, json={})

    def _search(self, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        cql = params["cql"]
        space = _cql_value(cql, r'space = "([^"]+)"')
        since_text = _cql_value(cql, r'lastmodified >= "([^"]+)"')
        until_text = _cql_value(cql, r'lastmodified <= "([^"]+)"')
        since = datetime.strptime(since_text, "%Y-%m-%d %H:%M") if since_text else None
        until = datetime.strptime(until_text, "%Y-%m-%d %H:%M") if until_text else None
        offset = int(params.get("cursor", "c-0").removeprefix("c-"))
        limit = int(params.get("limit", 25))
        expand = params.get("expand")
        self.searches.append({"space": space, "since": since_text, "offset": offset, "expand": expand})
        if self.fail_search_once_at == (space, offset):
            self.fail_search_once_at = None
            return httpx.Response(503, json={"message": "unavailable"})
        status = self.search_status.get(space)
        if status:
            return httpx.Response(status, json={"message": f"space {space} failed"})

        slim = expand is None
        items = sorted(
            (updated, page_id)
            for page_id, updated in self.spaces.get(space, {}).items()
            if (since is None or updated >= since)
            and (until is None or updated <= until)
            and not (slim and page_id in self.hidden_from_listing)
        )
        page = items[offset : offset + limit]
        results = []
        for updated, page_id in page:
            result: dict[str, Any] = {"id": page_id, "type": "page", "title": f"Page {page_id}"}
            if not slim:
                result["body"] = {"storage": {"value": f"<p>Revision <b>{updated.isoformat()}</b></p>"}}
                result["version"] = {"when": updated.strftime("%Y-%m-%dT%H:%M:%S.000Z")}
            results.append(result)
        links: dict[str, Any] = {"base": CONFLUENCE_BASE}
        if offset + limit < len(items):
            query = httpx.QueryParams({**dict(params), "cursor": f"c-{offset + limit}"})
            links["next"] = self.next_link_override or f"/rest/api/content/search?{query}"
        return httpx.Response(200, json={"results": results, "size": len(results), "_links": links})
