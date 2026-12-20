"""Azure DevOps connector syncer."""

from __future__ import annotations

import asyncio
import base64
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.indexing.source_identity import AZURE_DEVOPS_PROVIDER
from app.ingestion.source_code import ingest_source_directory
from app.logging import get_logger
from app.timeutil import utc_now_naive
from app.vectordb.delete import delete_chunks_by_repo

logger = get_logger(__name__)

AZURE_DEVOPS_API_VERSION = "7.1"
GIT_CLONE_TIMEOUT = 180


class AzureDevOpsSyncer(BaseSyncer):
    def _organization(self) -> str:
        org = str(self.config.get("organization") or "").strip().strip("/")
        if not org:
            raise ValueError("Azure DevOps organization is required")
        return org

    def _base_url(self) -> str:
        org = self._organization()
        if org.startswith("http://") or org.startswith("https://"):
            return org.rstrip("/")
        return f"https://dev.azure.com/{org}"

    def _pat(self) -> str:
        return (
            self.auth_data.get("access_token")
            or self.auth_data.get("api_key")
            or self.auth_data.get("pat")
            or self.auth_data.get("token")
            or ""
        )

    def _headers(self) -> dict[str, str]:
        pat = self._pat()
        if not pat:
            raise ValueError("Azure DevOps PAT is missing")
        encoded = base64.b64encode(f":{pat}".encode("utf-8")).decode("utf-8")
        return {
            "Authorization": f"Basic {encoded}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    async def sync(self) -> SyncResult:
        projects = [p for p in (self.config.get("projects") or []) if str(p).strip()]
        if not projects:
            self._report_progress("No projects configured", 0)
            return SyncResult()

        source_types = set(self.config.get("source_types") or ["work_items", "wiki", "repos"])
        base_url = self._base_url()
        run_started_at = utc_now_naive()
        cursor = self._get_delta_cursor()
        max_updated_at = cursor
        result = SyncResult()
        completed_projects: list[str] = []
        unlisted_wiki_projects: set[str] = set()

        async with httpx.AsyncClient(timeout=60) as client:
            for idx, project in enumerate(projects, start=1):
                try:
                    self._report_progress(f"Syncing project {project} ({idx}/{len(projects)})...", result.items_synced)

                    if "work_items" in source_types:
                        n, project_max = await self._sync_work_items(
                            client=client,
                            base_url=base_url,
                            project=project,
                            updated_since=cursor,
                            seen_at=run_started_at,
                        )
                        result.items_synced += n
                        if project_max and (max_updated_at is None or project_max > max_updated_at):
                            max_updated_at = project_max

                    if "wiki" in source_types:
                        n, wiki_max, wikis_listed = await self._sync_wikis(
                            client=client,
                            base_url=base_url,
                            project=project,
                            updated_since=cursor,
                            seen_at=run_started_at,
                        )
                        result.items_synced += n
                        if wiki_max and (max_updated_at is None or wiki_max > max_updated_at):
                            max_updated_at = wiki_max
                        if not wikis_listed:
                            unlisted_wiki_projects.add(project)

                    if "repos" in source_types:
                        n = await self._sync_repos(project)
                        result.items_synced += n

                    completed_projects.append(project)
                except Exception as exc:
                    logger.exception("azure_devops_project_sync_error", project=project)
                    result.errors.append(f"{project}: {exc}")

        # Only a cursor-less run lists every item, and only for projects and source types it listed.
        if cursor is None:
            listed_types = [
                ledger_type
                for config_type, ledger_type in (("work_items", "ado_work_item"), ("wiki", "ado_wiki"))
                if config_type in source_types
            ]
            for project in completed_projects:
                for source_type in listed_types:
                    if source_type == "ado_wiki" and project in unlisted_wiki_projects:
                        continue
                    await self._reconcile_deletes(
                        run_started_at=run_started_at,
                        source_type=source_type,
                        source_name_prefix=f"{project}/",
                    )

        # One cursor covers every project, so advancing it past a failed project would skip its changes.
        if not result.errors:
            await self._save_delta_cursor(max_updated_at or run_started_at)
        self._report_progress("Sync complete", result.items_synced)
        return result

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        return SyncResult()

    async def _sync_work_items(
        self,
        *,
        client: httpx.AsyncClient,
        base_url: str,
        project: str,
        updated_since: datetime | None,
        seen_at: datetime,
    ) -> tuple[int, datetime | None]:
        wiql = "Select [System.Id] From WorkItems"
        if updated_since:
            wiql += f" Where [System.ChangedDate] >= '{updated_since.strftime('%Y-%m-%dT%H:%M:%SZ')}'"
        wiql += " Order By [System.ChangedDate] Asc"

        wiql_resp = await client.post(
            f"{base_url}/{project}/_apis/wit/wiql?api-version={AZURE_DEVOPS_API_VERSION}",
            headers=self._headers(),
            json={"query": wiql},
        )
        wiql_resp.raise_for_status()
        ids = [int(item["id"]) for item in wiql_resp.json().get("workItems", []) if item.get("id")]
        if not ids:
            return 0, updated_since

        batch_resp = await client.post(
            f"{base_url}/_apis/wit/workitemsbatch?api-version={AZURE_DEVOPS_API_VERSION}",
            headers=self._headers(),
            json={
                "ids": ids,
                "fields": [
                    "System.Id",
                    "System.Title",
                    "System.State",
                    "System.WorkItemType",
                    "System.AssignedTo",
                    "System.ChangedDate",
                    "System.Description",
                ],
            },
        )
        batch_resp.raise_for_status()
        work_items = batch_resp.json().get("value", [])

        count = 0
        max_updated_at = updated_since
        for item in work_items:
            fields = item.get("fields", {})
            item_id = fields.get("System.Id")
            if not item_id:
                continue
            title = str(fields.get("System.Title") or "Untitled")
            state = str(fields.get("System.State") or "")
            work_item_type = str(fields.get("System.WorkItemType") or "")
            assigned = fields.get("System.AssignedTo")
            if isinstance(assigned, dict):
                assignee = str(assigned.get("displayName") or "")
            else:
                assignee = str(assigned or "")
            description = str(fields.get("System.Description") or "")
            updated_at = _parse_datetime(fields.get("System.ChangedDate"))
            if updated_at and (max_updated_at is None or updated_at > max_updated_at):
                max_updated_at = updated_at

            doc = (
                f"# {work_item_type} {item_id}: {title}\n\n"
                f"**State:** {state}\n"
                f"**Assignee:** {assignee}\n\n"
                f"{description}"
            )
            source_name = f"{project}/work-items/{item_id}"
            source_url = f"{base_url}/{project}/_workitems/edit/{item_id}"
            n = await self._ingest_if_changed(
                source_name=source_name,
                source_type="ado_work_item",
                text=doc,
                source_url=source_url,
                extra_metadata={
                    "project": project,
                    "work_item_id": item_id,
                    "work_item_type": work_item_type,
                    "state": state,
                    "assignee": assignee,
                },
                external_updated_at=updated_at,
                seen_at=seen_at,
            )
            count += n
        return count, max_updated_at

    async def _sync_wikis(
        self,
        *,
        client: httpx.AsyncClient,
        base_url: str,
        project: str,
        updated_since: datetime | None,
        seen_at: datetime,
    ) -> tuple[int, datetime | None, bool]:
        """Return (ingested, newest change, whether every wiki's page tree was listed)."""
        resp = await client.get(
            f"{base_url}/{project}/_apis/wiki/wikis?api-version={AZURE_DEVOPS_API_VERSION}",
            headers=self._headers(),
        )
        resp.raise_for_status()
        wikis = resp.json().get("value", [])
        count = 0
        max_updated_at = updated_since
        listed_all = True

        for wiki in wikis:
            wiki_id = wiki.get("id")
            wiki_name = wiki.get("name") or "wiki"
            if not wiki_id:
                listed_all = False
                continue

            page_resp = await client.get(
                f"{base_url}/{project}/_apis/wiki/wikis/{wiki_id}/pages",
                headers=self._headers(),
                params={
                    "path": "/",
                    "recursionLevel": "full",
                    "includeContent": "true",
                    "api-version": AZURE_DEVOPS_API_VERSION,
                },
            )
            # A 404 can mean an empty wiki or a permission or branch problem, so it is not a complete listing.
            if page_resp.status_code == 404:
                listed_all = False
                continue
            # Any other failure must fail the project, or reconciliation deletes this wiki's pages.
            page_resp.raise_for_status()
            root = page_resp.json()
            pages = _flatten_wiki_pages(root)
            for page in pages:
                remote_path = str(page.get("path") or "/")
                content = str(page.get("content") or "").strip()
                if not content:
                    continue
                last_modified = _parse_datetime(page.get("remoteUrlLastModified") or page.get("lastModified"))
                if last_modified and updated_since and last_modified < updated_since:
                    continue
                if last_modified and (max_updated_at is None or last_modified > max_updated_at):
                    max_updated_at = last_modified
                source_name = f"{project}/wiki/{wiki_name}{remote_path}"
                source_url = str(page.get("remoteUrl") or "")
                n = await self._ingest_if_changed(
                    source_name=source_name,
                    source_type="ado_wiki",
                    text=f"# {wiki_name}{remote_path}\n\n{content}",
                    source_url=source_url,
                    extra_metadata={"project": project, "wiki_name": wiki_name, "path": remote_path},
                    external_updated_at=last_modified,
                    seen_at=seen_at,
                )
                count += n
        return count, max_updated_at, listed_all

    async def _sync_repos(self, project: str) -> int:
        repos = [str(r).strip() for r in (self.config.get("repos") or []) if str(r).strip()]
        if not repos:
            return 0

        pat = self._pat()
        if not pat:
            return 0
        org = self._organization()
        base_url = self._base_url()
        total = 0
        for raw_repo in repos:
            repo_project, repo_name = _split_repo_ref(raw_repo, project)
            full_repo_name = f"{org}/{repo_project}/{repo_name}"
            clone_dir = Path(tempfile.mkdtemp())
            target_dir = clone_dir / repo_name
            clone_url = f"https://ado:{pat}@dev.azure.com/{org}/{repo_project}/_git/{repo_name}"
            try:
                delete_chunks_by_repo(
                    tenant_id=self.tenant_id,
                    project_id=self.project_id,
                    repo=full_repo_name,
                    repo_provider=AZURE_DEVOPS_PROVIDER,
                )
                proc = subprocess.run(
                    ["git", "clone", "--depth", "1", clone_url, str(target_dir)],
                    capture_output=True,
                    text=True,
                    timeout=GIT_CLONE_TIMEOUT,
                )
                if proc.returncode != 0:
                    logger.warning("azure_devops_clone_failed", repo=full_repo_name, stderr=proc.stderr[:300])
                    continue

                source_url_prefix = f"{base_url}/{repo_project}/_git/{repo_name}?path="
                count = await asyncio.to_thread(
                    ingest_source_directory,
                    dir_path=target_dir,
                    tenant_id=self.tenant_id,
                    project_id=self.project_id,
                    repo_name=full_repo_name,
                    source_url_prefix=source_url_prefix,
                    repo_provider=AZURE_DEVOPS_PROVIDER,
                    extra_metadata={"provider": self.instance.connector_id, "connector_instance_id": self.instance.id},
                )
                total += count
            finally:
                shutil.rmtree(clone_dir, ignore_errors=True)
        return total


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value
    text = str(value)
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)
    except ValueError:
        return None


def _flatten_wiki_pages(root: dict[str, Any]) -> list[dict[str, Any]]:
    pages: list[dict[str, Any]] = []

    def visit(node: dict[str, Any]) -> None:
        pages.append(node)
        for child in node.get("subPages", []) or []:
            if isinstance(child, dict):
                visit(child)

    if isinstance(root, dict):
        visit(root)
    return pages


def _split_repo_ref(repo_ref: str, default_project: str) -> tuple[str, str]:
    normalized = repo_ref.strip().strip("/")
    if "/" not in normalized:
        return default_project, normalized
    project, repo = normalized.split("/", 1)
    return project, repo
