"""GitHub connector syncer.

Handles full and incremental sync of:
- Repository source code
- Issues (with comments)
- Pull requests (with review comments)
- Wiki pages
- Discussions (via GraphQL)
- README / docs folder
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.indexing.source_identity import GITHUB_PROVIDER
from app.ingestion.source_code import ingest_source_directory
from app.logging import get_logger
from app.vectordb.delete import delete_chunks_by_repo

logger = get_logger(__name__)

GITHUB_API = "https://api.github.com"
GITHUB_GRAPHQL = "https://api.github.com/graphql"
GIT_CLONE_TIMEOUT = 180


def _parse_github_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        # GitHub returns ISO8601 like 2024-01-01T12:00:00Z
        normalized = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except ValueError:
        return None


class GitHubSyncer(BaseSyncer):
    # ------------------------------------------------------------------
    # HTTP helpers
    # ------------------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def _get_paginated(self, client: httpx.AsyncClient, url: str, params: dict | None = None) -> list[dict]:
        """Fetch all pages of a GitHub REST endpoint."""
        params = dict(params or {})
        params.setdefault("per_page", "100")
        results: list[dict] = []
        while url:
            resp = await client.get(url, headers=self._headers(), params=params)
            resp.raise_for_status()
            results.extend(resp.json())
            url = resp.links.get("next", {}).get("url")
            params = {}
        return results

    async def _graphql(self, client: httpx.AsyncClient, query: str, variables: dict | None = None) -> dict:
        resp = await client.post(
            GITHUB_GRAPHQL,
            headers=self._headers(),
            json={"query": query, "variables": variables or {}},
        )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Full sync
    # ------------------------------------------------------------------

    async def sync(self) -> SyncResult:
        repos = self.config.get("repos", [])
        source_types = set(self.config.get("source_types", [
            "repository", "issues", "pull_requests", "wiki", "discussions", "readme", "commits",
        ]))

        result = SyncResult()
        total_repos = len(repos)

        async with httpx.AsyncClient(timeout=60) as client:
            for repo_idx, repo in enumerate(repos, 1):
                repo_short = repo.split("/")[-1]
                logger.info("github_sync_repo_start", repo=repo, source_types=list(source_types))
                try:
                    if "repository" in source_types:
                        self._report_progress(f"Cloning {repo_short} ({repo_idx}/{total_repos})...", result.items_synced)
                        delete_chunks_by_repo(
                            tenant_id=self.tenant_id,
                            project_id=self.project_id,
                            repo=repo,
                            repo_provider=GITHUB_PROVIDER,
                        )
                        n = await self._sync_code(repo)
                        result.items_synced += n

                    if "issues" in source_types:
                        self._report_progress(f"Syncing issues from {repo_short}...", result.items_synced)
                        n = await self._sync_issues(client, repo)
                        result.items_synced += n

                    if "pull_requests" in source_types:
                        self._report_progress(f"Syncing PRs from {repo_short}...", result.items_synced)
                        n = await self._sync_pull_requests(client, repo)
                        result.items_synced += n

                    if "commits" in source_types:
                        self._report_progress(f"Syncing commits from {repo_short}...", result.items_synced)
                        n = await self._sync_commits(client, repo)
                        result.items_synced += n

                    if "wiki" in source_types:
                        self._report_progress(f"Syncing wiki from {repo_short}...", result.items_synced)
                        n = await self._sync_wiki(repo)
                        result.items_synced += n

                    if "discussions" in source_types:
                        self._report_progress(f"Syncing discussions from {repo_short}...", result.items_synced)
                        n = await self._sync_discussions(client, repo)
                        result.items_synced += n

                    if "readme" in source_types:
                        self._report_progress(f"Syncing docs from {repo_short}...", result.items_synced)
                        n = await self._sync_readme(client, repo)
                        result.items_synced += n

                    self._report_progress(f"Completed {repo_short} ({repo_idx}/{total_repos})", result.items_synced)

                except Exception as exc:
                    msg = f"{repo}: {exc}"
                    logger.exception("github_sync_repo_error", repo=repo)
                    result.errors.append(msg)
                    self._report_progress(f"Error on {repo_short}: {str(exc)[:80]}", result.items_synced)

        self._report_progress("Sync complete", result.items_synced)
        return result

    def checkpoint_units(self) -> list[str]:
        repos = [str(repo).strip() for repo in self.config.get("repos", [])]
        return list(dict.fromkeys(repo for repo in repos if repo))

    async def sync_unit(self, unit: str) -> SyncResult:
        return await self.sync_repo(unit)

    async def sync_repo(self, repo: str) -> SyncResult:
        """Sync a single repo; the framework adapter checkpoints after each one."""
        source_types = set(self.config.get("source_types", [
            "repository", "issues", "pull_requests", "wiki", "discussions", "readme", "commits",
        ]))
        result = SyncResult()
        repo_short = repo.split("/")[-1]

        async with httpx.AsyncClient(timeout=60) as client:
            try:
                if "repository" in source_types:
                    self._report_progress(f"Cloning {repo_short}...", result.items_synced)
                    delete_chunks_by_repo(
                        tenant_id=self.tenant_id,
                        project_id=self.project_id,
                        repo=repo,
                        repo_provider=GITHUB_PROVIDER,
                    )
                    n = await self._sync_code(repo)
                    result.items_synced += n

                if "issues" in source_types:
                    self._report_progress(f"Syncing issues from {repo_short}...", result.items_synced)
                    n = await self._sync_issues(client, repo)
                    result.items_synced += n

                if "pull_requests" in source_types:
                    self._report_progress(f"Syncing PRs from {repo_short}...", result.items_synced)
                    n = await self._sync_pull_requests(client, repo)
                    result.items_synced += n

                if "commits" in source_types:
                    self._report_progress(f"Syncing commits from {repo_short}...", result.items_synced)
                    n = await self._sync_commits(client, repo)
                    result.items_synced += n

                if "wiki" in source_types:
                    self._report_progress(f"Syncing wiki from {repo_short}...", result.items_synced)
                    n = await self._sync_wiki(repo)
                    result.items_synced += n

                if "discussions" in source_types:
                    self._report_progress(f"Syncing discussions from {repo_short}...", result.items_synced)
                    n = await self._sync_discussions(client, repo)
                    result.items_synced += n

                if "readme" in source_types:
                    self._report_progress(f"Syncing docs from {repo_short}...", result.items_synced)
                    n = await self._sync_readme(client, repo)
                    result.items_synced += n

                self._report_progress(f"Completed {repo_short}", result.items_synced)
            except Exception as exc:
                msg = f"{repo}: {exc}"
                logger.exception("github_sync_repo_error", repo=repo)
                result.errors.append(msg)
                self._report_progress(f"Error on {repo_short}: {str(exc)[:80]}", result.items_synced)

        return result

    # ------------------------------------------------------------------
    # Incremental (webhook) sync
    # ------------------------------------------------------------------

    async def sync_incremental(self, event_type: str, payload: dict[str, Any]) -> SyncResult:
        result = SyncResult()
        repo = payload.get("repository", {}).get("full_name", "")
        if not repo:
            return result

        async with httpx.AsyncClient(timeout=30) as client:
            try:
                if event_type == "issues":
                    n = await self._sync_single_issue(client, repo, payload.get("issue", {}))
                    result.items_synced += n

                elif event_type == "pull_request":
                    n = await self._sync_single_pr(client, repo, payload.get("pull_request", {}))
                    result.items_synced += n

                elif event_type == "push":
                    delete_chunks_by_repo(
                        tenant_id=self.tenant_id,
                        project_id=self.project_id,
                        repo=repo,
                        repo_provider=GITHUB_PROVIDER,
                    )
                    n = await self._sync_code(repo)
                    result.items_synced += n

                elif event_type == "discussion":
                    n = await self._sync_single_discussion(client, repo, payload.get("discussion", {}))
                    result.items_synced += n

            except Exception as exc:
                logger.exception("github_incremental_sync_error", event_type=event_type, repo=repo)
                result.errors.append(str(exc))

        return result

    # ------------------------------------------------------------------
    # Source code
    # ------------------------------------------------------------------

    async def _sync_code(self, repo: str) -> int:
        clone_dir = Path(tempfile.mkdtemp())
        clone_url = f"https://x-access-token:{self.token}@github.com/{repo}.git"
        repo_name = repo.split("/")[-1]

        try:
            proc = subprocess.run(
                ["git", "clone", "--depth", "1", clone_url, str(clone_dir / repo_name)],
                capture_output=True, text=True, timeout=GIT_CLONE_TIMEOUT,
            )
            if proc.returncode != 0:
                logger.warning("github_clone_failed", repo=repo, stderr=proc.stderr[:300])
                return 0

            source_url_prefix = f"https://github.com/{repo}/blob/HEAD"
            count = await asyncio.to_thread(
                ingest_source_directory,
                dir_path=clone_dir / repo_name,
                tenant_id=self.tenant_id,
                project_id=self.project_id,
                repo_name=repo,
                source_url_prefix=source_url_prefix,
                repo_provider=GITHUB_PROVIDER,
                extra_metadata={"provider": self.instance.connector_id, "connector_instance_id": self.instance.id},
            )
            logger.info("github_code_synced", repo=repo, chunks=count)
            return count
        finally:
            shutil.rmtree(clone_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Issues
    # ------------------------------------------------------------------

    async def _sync_issues(self, client: httpx.AsyncClient, repo: str) -> int:
        issues = await self._get_paginated(client, f"{GITHUB_API}/repos/{repo}/issues", {"state": "all"})
        count = 0
        for issue in issues:
            if issue.get("pull_request"):
                continue
            count += await self._sync_single_issue(client, repo, issue)
        logger.info("github_issues_synced", repo=repo, count=count)
        return count

    async def _sync_single_issue(self, client: httpx.AsyncClient, repo: str, issue: dict) -> int:
        number = issue.get("number", 0)
        title = issue.get("title", "")
        body = issue.get("body") or ""
        state = issue.get("state", "open")
        labels = [l["name"] for l in issue.get("labels", [])]
        author = issue.get("user", {}).get("login", "")
        assignees = issue.get("assignees") or []
        assignee_logins = [a.get("login", "") for a in assignees if a.get("login")]
        primary_assignee = assignee_logins[0] if assignee_logins else ""
        updated_at = _parse_github_datetime(issue.get("updated_at"))

        comments_resp = await self._get_paginated(
            client, f"{GITHUB_API}/repos/{repo}/issues/{number}/comments",
        )
        comments_text = "\n\n".join(
            f"**{c.get('user', {}).get('login', 'unknown')}**: {c.get('body', '')}"
            for c in comments_resp
        )

        doc = f"# Issue #{number}: {title}\n\n**State:** {state}\n**Labels:** {', '.join(labels)}\n**Author:** {author}\n\n{body}"
        if comments_text:
            doc += f"\n\n## Comments\n\n{comments_text}"

        return await self._ingest_text(
            text=doc,
            source_name=f"{repo}/issues/{number}",
            source_type="github_issue",
            source_url=f"https://github.com/{repo}/issues/{number}",
            extra_metadata={
                "repo": repo,
                "issue_number": number,
                "state": state,
                "labels": labels,
                "author": author,
                "actor_id": author,
                "actor_login": author,
                "assignee_id": primary_assignee,
                "assignee_login": primary_assignee,
            },
            source_updated_at=updated_at,
        )

    # ------------------------------------------------------------------
    # Pull requests
    # ------------------------------------------------------------------

    async def _sync_pull_requests(self, client: httpx.AsyncClient, repo: str) -> int:
        prs = await self._get_paginated(client, f"{GITHUB_API}/repos/{repo}/pulls", {"state": "all"})
        count = 0
        for pr in prs:
            count += await self._sync_single_pr(client, repo, pr)
        logger.info("github_prs_synced", repo=repo, count=count)
        return count

    async def _sync_single_pr(self, client: httpx.AsyncClient, repo: str, pr: dict) -> int:
        number = pr.get("number", 0)
        title = pr.get("title", "")
        body = pr.get("body") or ""
        state = pr.get("state", "open")
        merged = pr.get("merged", False)
        author = pr.get("user", {}).get("login", "")
        updated_at = _parse_github_datetime(pr.get("merged_at") or pr.get("updated_at"))

        reviews = await self._get_paginated(
            client, f"{GITHUB_API}/repos/{repo}/pulls/{number}/reviews",
        )
        review_text = "\n\n".join(
            f"**{r.get('user', {}).get('login', 'unknown')}** ({r.get('state', '')}): {r.get('body') or ''}"
            for r in reviews if r.get("body")
        )

        review_comments = await self._get_paginated(
            client, f"{GITHUB_API}/repos/{repo}/pulls/{number}/comments",
        )
        review_comments_text = "\n\n".join(
            f"**{c.get('user', {}).get('login', 'unknown')}** (on {c.get('path', '?')}:{c.get('line', '?')}): {c.get('body', '')}"
            for c in review_comments if c.get("body")
        )
        if review_comments_text:
            review_text = f"{review_text}\n\n## Inline review comments\n\n{review_comments_text}" if review_text else f"## Inline review comments\n\n{review_comments_text}"

        doc = (
            f"# PR #{number}: {title}\n\n"
            f"**State:** {state}\n**Merged:** {merged}\n**Author:** {author}\n\n"
            f"{body}"
        )
        if review_text:
            doc += f"\n\n## Reviews\n\n{review_text}"

        return await self._ingest_text(
            text=doc,
            source_name=f"{repo}/pull/{number}",
            source_type="github_pr",
            source_url=f"https://github.com/{repo}/pull/{number}",
            extra_metadata={
                "repo": repo,
                "pr_number": number,
                "state": state,
                "merged": merged,
                "author": author,
                "actor_id": author,
                "actor_login": author,
                "assignee_id": author,
                "assignee_login": author,
            },
            source_updated_at=updated_at,
        )

    # ------------------------------------------------------------------
    # Commits
    # ------------------------------------------------------------------

    async def _sync_commits(self, client: httpx.AsyncClient, repo: str) -> int:
        # Cap at first 3 pages (300 commits) to keep sync bounded.
        commits: list[dict] = []
        url: str | None = f"{GITHUB_API}/repos/{repo}/commits"
        params: dict[str, str] = {"per_page": "100"}
        for _ in range(3):
            if not url:
                break
            resp = await client.get(url, headers=self._headers(), params=params)
            resp.raise_for_status()
            batch = resp.json()
            if not isinstance(batch, list):
                break
            commits.extend(batch)
            url = resp.links.get("next", {}).get("url")
            params = {}

        count = 0
        for commit in commits:
            sha = commit.get("sha") or ""
            if not sha:
                continue
            short_sha = sha[:7]
            commit_info = commit.get("commit") or {}
            message = (commit_info.get("message") or "").strip() or "(no message)"
            author_login = (commit.get("author") or {}).get("login") or ""
            author_name = (commit_info.get("author") or {}).get("name") or author_login or "unknown"
            actor = author_login or author_name
            updated_at = _parse_github_datetime(
                (commit_info.get("committer") or {}).get("date")
                or (commit_info.get("author") or {}).get("date")
            )
            html_url = commit.get("html_url") or f"https://github.com/{repo}/commit/{sha}"
            doc = (
                f"# Commit {short_sha}\n\n"
                f"**Repo:** {repo}\n**Author:** {actor}\n\n"
                f"{message}"
            )
            count += await self._ingest_text(
                text=doc,
                source_name=f"{repo}/commit/{sha}",
                source_type="github_commit",
                source_url=html_url,
                extra_metadata={
                    "repo": repo,
                    "commit_sha": sha,
                    "author": actor,
                    "actor_id": actor,
                    "actor_login": actor,
                },
                source_updated_at=updated_at,
            )
        logger.info("github_commits_synced", repo=repo, count=count)
        return count

    # ------------------------------------------------------------------
    # Wiki
    # ------------------------------------------------------------------

    async def _sync_wiki(self, repo: str) -> int:
        clone_dir = Path(tempfile.mkdtemp())
        wiki_url = f"https://x-access-token:{self.token}@github.com/{repo}.wiki.git"
        repo_name = repo.split("/")[-1] + "-wiki"

        try:
            proc = subprocess.run(
                ["git", "clone", "--depth", "1", wiki_url, str(clone_dir / repo_name)],
                capture_output=True, text=True, timeout=GIT_CLONE_TIMEOUT,
            )
            if proc.returncode != 0:
                logger.info("github_wiki_not_found", repo=repo)
                return 0

            wiki_dir = clone_dir / repo_name
            count = 0
            for md_file in wiki_dir.rglob("*.md"):
                content = md_file.read_text(encoding="utf-8", errors="replace")
                if not content.strip():
                    continue
                page_name = md_file.stem
                count += await self._ingest_text(
                    text=content,
                    source_name=f"{repo}/wiki/{page_name}",
                    source_type="github_wiki",
                    source_url=f"https://github.com/{repo}/wiki/{page_name}",
                    extra_metadata={"repo": repo, "wiki_page": page_name},
                )
            logger.info("github_wiki_synced", repo=repo, pages=count)
            return count
        finally:
            shutil.rmtree(clone_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Discussions (GraphQL)
    # ------------------------------------------------------------------

    _DISCUSSIONS_QUERY = """
    query($owner: String!, $name: String!, $cursor: String) {
      repository(owner: $owner, name: $name) {
        discussions(first: 50, after: $cursor) {
          pageInfo { hasNextPage endCursor }
          nodes {
            number
            title
            body
            url
            author { login }
            category { name }
            answer { body author { login } }
            comments(first: 10) {
              nodes { body author { login } }
            }
          }
        }
      }
    }
    """

    async def _sync_discussions(self, client: httpx.AsyncClient, repo: str) -> int:
        owner, name = repo.split("/", 1)
        cursor = None
        count = 0

        while True:
            data = await self._graphql(client, self._DISCUSSIONS_QUERY, {
                "owner": owner, "name": name, "cursor": cursor,
            })
            repo_data = data.get("data", {}).get("repository")
            if not repo_data:
                break
            discussions_data = repo_data.get("discussions", {})
            nodes = discussions_data.get("nodes", [])

            for disc in nodes:
                count += await self._sync_single_discussion_data(repo, disc)

            page_info = discussions_data.get("pageInfo", {})
            if not page_info.get("hasNextPage"):
                break
            cursor = page_info.get("endCursor")

        logger.info("github_discussions_synced", repo=repo, count=count)
        return count

    async def _sync_single_discussion(self, client: httpx.AsyncClient, repo: str, discussion: dict) -> int:
        number = discussion.get("number", 0)
        owner, name = repo.split("/", 1)

        query = """
        query($owner: String!, $name: String!, $number: Int!) {
          repository(owner: $owner, name: $name) {
            discussion(number: $number) {
              number title body url
              author { login }
              category { name }
              answer { body author { login } }
              comments(first: 20) {
                nodes { body author { login } }
              }
            }
          }
        }
        """
        data = await self._graphql(client, query, {"owner": owner, "name": name, "number": number})
        disc = data.get("data", {}).get("repository", {}).get("discussion")
        if not disc:
            return 0
        return await self._sync_single_discussion_data(repo, disc)

    async def _sync_single_discussion_data(self, repo: str, disc: dict) -> int:
        number = disc.get("number", 0)
        title = disc.get("title", "")
        body = disc.get("body") or ""
        url = disc.get("url", f"https://github.com/{repo}/discussions/{number}")
        author = (disc.get("author") or {}).get("login", "unknown")
        category = (disc.get("category") or {}).get("name", "")

        answer = disc.get("answer")
        comments = disc.get("comments", {}).get("nodes", [])

        doc = f"# Discussion #{number}: {title}\n\n**Category:** {category}\n**Author:** {author}\n\n{body}"

        if answer:
            a_author = (answer.get("author") or {}).get("login", "unknown")
            doc += f"\n\n## Accepted Answer (by {a_author})\n\n{answer.get('body', '')}"

        if comments:
            doc += "\n\n## Comments\n"
            for c in comments:
                c_author = (c.get("author") or {}).get("login", "unknown")
                doc += f"\n**{c_author}**: {c.get('body', '')}\n"

        return await self._ingest_text(
            text=doc,
            source_name=f"{repo}/discussions/{number}",
            source_type="github_discussion",
            source_url=url,
            extra_metadata={"repo": repo, "discussion_number": number, "category": category, "author": author},
        )

    # ------------------------------------------------------------------
    # README / docs
    # ------------------------------------------------------------------

    async def _sync_readme(self, client: httpx.AsyncClient, repo: str) -> int:
        count = 0

        try:
            resp = await client.get(
                f"{GITHUB_API}/repos/{repo}/readme",
                headers={**self._headers(), "Accept": "application/vnd.github.raw+json"},
            )
            if resp.status_code == 200:
                count += await self._ingest_text(
                    text=resp.text,
                    source_name=f"{repo}/README.md",
                    source_type="document",
                    source_url=f"https://github.com/{repo}/blob/HEAD/README.md",
                    extra_metadata={"repo": repo},
                )
        except httpx.HTTPError:
            pass

        try:
            resp = await client.get(
                f"{GITHUB_API}/repos/{repo}/contents/docs",
                headers=self._headers(),
            )
            if resp.status_code == 200:
                files = resp.json()
                for f in files:
                    if not f.get("name", "").endswith((".md", ".txt", ".rst")):
                        continue
                    file_resp = await client.get(
                        f["download_url"],
                        headers=self._headers(),
                    )
                    if file_resp.status_code == 200:
                        count += await self._ingest_text(
                            text=file_resp.text,
                            source_name=f"{repo}/docs/{f['name']}",
                            source_type="document",
                            source_url=f"https://github.com/{repo}/blob/HEAD/docs/{f['name']}",
                            extra_metadata={"repo": repo},
                        )
        except httpx.HTTPError:
            pass

        logger.info("github_readme_synced", repo=repo, count=count)
        return count
