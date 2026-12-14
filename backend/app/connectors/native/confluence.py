"""Native Confluence connector (CF-6).

One ``load_from_checkpoint`` call fetches one CQL search page of one space. The checkpoint keeps
the remaining spaces, the relative ``_links.next`` path of the current space, each space's
``since`` snapshot and the newest ``lastmodified`` seen. Rules (EKR-004, same as Jira):

- Each space syncs from its own cursor. A space with an unresolved entity failure syncs from
  ``min(cursor, failed window start)``.
- A space that returns 400/404 becomes an entity failure and keeps its previous cursor.
- 401/403 fail the attempt permanently.
- Deletes come only from pruning against a slim page-ID listing of every configured space. A
  page that moved to another space counts as missing from the old one.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import html2text
import httpx
from pydantic import Field

from app.config import get_settings
from app.connectors.framework.interfaces import CheckpointedConnector, ConnectorItem, SlimConnector
from app.connectors.framework.models import (
    CheckpointDone,
    ConnectorCheckpoint,
    ConnectorDocument,
    ConnectorFailure,
    SlimDocument,
)
from app.connectors.native.atlassian import (
    AtlassianSite,
    ceil_minute,
    configured_scopes,
    initial_scope_since,
    scope_cursor_payload,
)
from app.connectors.rate_limit import SourceApiLimiter
from app.connectors.sync_lock import PermanentSyncError
from app.logging import get_logger
from app.models.db import ConnectorInstance

logger = get_logger(__name__)

CONFLUENCE_SOURCE_TYPE = "confluence_page"
# Confluence returns at most 50 results per page when bodies are expanded.
DEFAULT_PAGE_SIZE = 25
SLIM_PAGE_SIZE = 100
CQL_TIME_FORMAT = "%Y-%m-%d %H:%M"
SEARCH_PATH = "/rest/api/content/search"
# The provider's next link must stay on the configured site and endpoint.
_NEXT_LINK = re.compile(r"^/rest/api/content/search\?[^\s]*$")


class ConfluenceCheckpoint(ConnectorCheckpoint):
    initialized: bool = False
    spaces_remaining: list[str] = Field(default_factory=list)
    next_path: str | None = None
    since: dict[str, datetime | None] = Field(default_factory=dict)
    newest: dict[str, datetime] = Field(default_factory=dict)
    failed_spaces: list[str] = Field(default_factory=list)


def _cql_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build_cql(space_key: str, since: datetime | None, until: datetime | None) -> str:
    clauses = [f"space = {_cql_string(space_key)}", "type = page"]
    if since is not None:
        clauses.append(f'lastmodified >= "{since.strftime(CQL_TIME_FORMAT)}"')
    if until is not None:
        clauses.append(f'lastmodified <= "{ceil_minute(until).strftime(CQL_TIME_FORMAT)}"')
    return " AND ".join(clauses) + " ORDER BY lastmodified ASC"


def html_to_text(html: str) -> str:
    """Confluence storage format (XHTML) to plain text with links kept."""
    if not html or not html.strip():
        return ""
    converter = html2text.HTML2Text()
    converter.ignore_links = False
    converter.ignore_images = True
    converter.body_width = 0
    return converter.handle(html).strip()


def parse_confluence_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)
    except ValueError:
        return None


def page_to_document(page: dict[str, Any], *, space_key: str, base_url: str) -> ConnectorDocument:
    page_id = str(page.get("id", ""))
    title = page.get("title") or "Untitled"
    body = ((page.get("body") or {}).get("storage") or {}).get("value", "")
    text = html_to_text(body) or title
    return ConnectorDocument(
        source_name=f"{space_key}/{page_id}",
        source_type=CONFLUENCE_SOURCE_TYPE,
        text=f"# {title}\n\n{text}",
        source_url=f"{base_url}/pages/viewpage.action?pageId={page_id}",
        updated_at=parse_confluence_datetime((page.get("version") or {}).get("when")),
        metadata={"space_key": space_key, "page_id": page_id, "title": title},
    )


def _next_path(data: dict[str, Any]) -> str | None:
    link = (data.get("_links") or {}).get("next")
    if not link:
        return None
    if not _NEXT_LINK.match(link):
        raise RuntimeError("Confluence returned an unexpected next link")
    return link


class ConfluenceConnector(CheckpointedConnector[ConfluenceCheckpoint], SlimConnector):
    checkpoint_model = ConfluenceCheckpoint
    slim_source_types = frozenset({CONFLUENCE_SOURCE_TYPE})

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
        self.page_size = page_size
        self.site = AtlassianSite(
            instance,
            product="Confluence",
            base_url_example="https://your-domain.atlassian.net/wiki",
            per_second=lambda: get_settings().connector_confluence_requests_per_second,
            transport=transport,
            limiter=limiter,
        )

    def _spaces(self) -> list[str]:
        return configured_scopes(self.instance, "spaces")

    def _initial_checkpoint(self) -> ConfluenceCheckpoint:
        spaces = self._spaces()
        since = initial_scope_since(self.instance, spaces, self.entity_backfill, entity_kind="space")
        return ConfluenceCheckpoint(initialized=True, spaces_remaining=spaces, since=since)

    def _cursor_payload(self, checkpoint: ConfluenceCheckpoint) -> str:
        return scope_cursor_payload(
            self.instance,
            self._spaces(),
            failed=checkpoint.failed_spaces,
            newest=checkpoint.newest,
            since=checkpoint.since,
        )

    def _finish_space(self, checkpoint: ConfluenceCheckpoint, *, failed: bool) -> ConfluenceCheckpoint:
        space = checkpoint.spaces_remaining[0]
        remaining = checkpoint.spaces_remaining[1:]
        failed_spaces = [*checkpoint.failed_spaces, space] if failed else checkpoint.failed_spaces
        next_checkpoint = checkpoint.model_copy(
            update={
                "spaces_remaining": remaining,
                "next_path": None,
                "failed_spaces": failed_spaces,
                "has_more": bool(remaining),
            }
        )
        if not remaining:
            self.pending_cursor = self._cursor_payload(next_checkpoint)
        return next_checkpoint

    async def load_from_checkpoint(
        self, start: datetime | None, end: datetime, checkpoint: ConfluenceCheckpoint
    ) -> AsyncIterator[ConnectorItem]:
        base_url = self.site.base_url()
        if not checkpoint.initialized:
            checkpoint = self._initial_checkpoint()
        if not checkpoint.spaces_remaining:
            self.pending_cursor = self._cursor_payload(checkpoint)
            yield CheckpointDone(checkpoint.model_copy(update={"has_more": False}))
            return

        space = checkpoint.spaces_remaining[0]
        self.report_progress(f"Syncing Confluence space {space}...")
        if checkpoint.next_path:
            url, params = f"{base_url}{checkpoint.next_path}", None
        else:
            url = f"{base_url}{SEARCH_PATH}"
            params = {
                "cql": build_cql(space, checkpoint.since.get(space), end),
                "limit": self.page_size,
                "expand": "body.storage,version",
            }
        async with self.site.client() as client:
            resp = await self.site.send(client, "GET", url, params=params)
        if resp.status_code in (401, 403):
            raise PermanentSyncError(f"Confluence returned {resp.status_code} for space {space}")
        if resp.status_code in (400, 404):
            logger.warning("confluence_space_unavailable", space_key=space, status_code=resp.status_code)
            yield ConnectorFailure(entity_id=f"space:{space}", message=f"Confluence space {space} returned {resp.status_code}")
            yield CheckpointDone(self._finish_space(checkpoint, failed=True))
            return
        resp.raise_for_status()
        data = resp.json()
        pages = data.get("results") or []
        next_path = _next_path(data)

        newest = checkpoint.newest.get(space)
        for page in pages:
            document = page_to_document(page, space_key=space, base_url=base_url)
            if document.updated_at is not None and (newest is None or document.updated_at > newest):
                newest = document.updated_at
            yield document
        if newest is not None:
            checkpoint = checkpoint.model_copy(update={"newest": {**checkpoint.newest, space: newest}})

        if pages and next_path:
            yield CheckpointDone(checkpoint.model_copy(update={"next_path": next_path, "has_more": True}))
            return
        logger.info("confluence_space_synced", space_key=space)
        yield CheckpointDone(self._finish_space(checkpoint, failed=False))

    async def list_slim_documents(self) -> AsyncIterator[list[SlimDocument]]:
        base_url = self.site.base_url()
        async with self.site.client() as client:
            for space in self._spaces():
                url = f"{base_url}{SEARCH_PATH}"
                params: dict[str, Any] | None = {"cql": build_cql(space, None, None), "limit": SLIM_PAGE_SIZE}
                while True:
                    resp = await self.site.send(client, "GET", url, params=params)
                    if resp.status_code != 200:
                        raise RuntimeError(f"Confluence page listing for space {space} returned {resp.status_code}")
                    data = resp.json()
                    pages = data.get("results") or []
                    if pages:
                        yield [
                            SlimDocument(source_name=f"{space}/{page.get('id', '')}", source_type=CONFLUENCE_SOURCE_TYPE)
                            for page in pages
                        ]
                    next_path = _next_path(data)
                    if not pages or not next_path:
                        break
                    url, params = f"{base_url}{next_path}", None

    async def confirm_missing(self, candidates: list[SlimDocument]) -> set[str]:
        """Rows of removed spaces are gone; others are gone when the page 404s, is trashed, or moved space."""
        spaces = set(self._spaces())
        missing: set[str] = set()
        to_check: list[tuple[str, str, str]] = []
        for candidate in candidates:
            space, _, page_id = candidate.source_name.partition("/")
            if space not in spaces or not page_id:
                missing.add(candidate.source_name)
            elif not page_id.isdigit():
                logger.warning("confluence_prune_unexpected_page_id", source_name=candidate.source_name)
            else:
                to_check.append((candidate.source_name, space, page_id))
        if not to_check:
            return missing

        base_url = self.site.base_url()
        async with self.site.client() as client:
            for source_name, space, page_id in to_check:
                resp = await self.site.send(
                    client, "GET", f"{base_url}/rest/api/content/{page_id}", params={"expand": "space"}
                )
                if resp.status_code == 404:
                    missing.add(source_name)
                elif resp.status_code == 200:
                    page = resp.json()
                    if page.get("status") == "trashed" or (page.get("space") or {}).get("key") != space:
                        missing.add(source_name)
                else:
                    logger.warning("confluence_prune_lookup_inconclusive", page_id=page_id, status_code=resp.status_code)
        return missing
