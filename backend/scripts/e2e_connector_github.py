"""Real end-to-end check of the GitHub connector on the isolated dev stack.

Expectations are derived from the GitHub API before the sync runs, printed, then asserted against
the :8100 API, dev Postgres (:5433), dev Qdrant (:6334) and a scoped chat answer.

Run with the dev runtime overrides (start-dev.sh sources .env, then apply_dev_runtime_overrides):

    GITHUB_E2E_TOKEN="$(gh auth token)" python scripts/e2e_connector_github.py

Options: --repo owner/name (default jeevan-vj/kids-chess-teacher), --worker-log PATH (checks that
every connector task id is delivered once), --skip-chat, --keep (leave the E2E tenant and points).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import delete, func, select

from app.config import get_settings
from app.connectors.crypto import encrypt_auth_data
from app.indexing.source_identity import GITHUB_PROVIDER
from app.ingestion.source_code import SUPPORTED_EXTENSIONS
from app.models.db import (
    ConnectorDocBatch,
    ConnectorInstance,
    ConnectorSyncError,
    ConnectorSyncItem,
    Project,
    SessionLocal,
    SyncLog,
    Tenant,
    user_tenants,
)

API = os.getenv("E2E_API_BASE", "http://127.0.0.1:8100")
GITHUB_API = "https://api.github.com"
SOURCE_TYPES = ["repository", "issues", "pull_requests", "commits", "readme"]
COMMIT_CAP = 300
SYNC_TIMEOUT_SECONDS = 600
CHAT_QUESTION = "What does the Kids Chess Teacher app teach, and how does it help kids learn board coordinates?"


@dataclass
class Expected:
    code_files: set[str]
    commit_names: set[str]
    document_names: set[str]
    issue_names: set[str]
    pr_names: set[str]

    def by_type(self) -> dict[str, set[str]]:
        types = {
            "source_code": self.code_files,
            "github_commit": self.commit_names,
            "document": self.document_names,
            "github_issue": self.issue_names,
            "github_pr": self.pr_names,
        }
        return {k: v for k, v in types.items() if v}

    @property
    def staged_docs(self) -> int:
        return len(self.commit_names) + len(self.document_names) + len(self.issue_names) + len(self.pr_names)


@dataclass
class Report:
    checks: list[tuple[str, bool, str]] = field(default_factory=list)
    gaps: list[tuple[str, str]] = field(default_factory=list)

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append((name, ok, detail))
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""))
        return ok

    def gap(self, name: str, detail: str) -> None:
        self.gaps.append((name, detail))
        print(f"  [GAP ] {name}: {detail}")

    @property
    def failed(self) -> list[str]:
        return [name for name, ok, _ in self.checks if not ok]


def guard_dev_stack() -> None:
    settings = get_settings()
    problems = []
    if ":5433/" not in settings.database_url:
        problems.append("DATABASE_URL is not the dev Postgres on :5433")
    if ":6334" not in settings.qdrant_url:
        problems.append("QDRANT_URL is not the dev Qdrant on :6334")
    if ":8100" not in API:
        problems.append("E2E_API_BASE is not the dev API on :8100")
    if problems:
        sys.exit("Refusing to run: " + "; ".join(problems))


def gh_get(client: httpx.Client, path: str, **params: Any) -> httpx.Response:
    return client.get(f"{GITHUB_API}{path}", params=params or None)


def gh_paginate(client: httpx.Client, path: str, **params: Any) -> list[dict]:
    items: list[dict] = []
    page = 1
    while True:
        r = gh_get(client, path, per_page=100, page=page, **params)
        r.raise_for_status()
        batch = r.json()
        items.extend(batch)
        if len(batch) < 100:
            return items
        page += 1


def derive_expected(gh: httpx.Client, repo: str) -> Expected:
    meta = gh_get(gh, f"/repos/{repo}")
    meta.raise_for_status()
    branch = meta.json()["default_branch"]
    tree = gh_get(gh, f"/repos/{repo}/git/trees/{branch}", recursive=1)
    tree.raise_for_status()
    code_files = {
        node["path"]
        for node in tree.json()["tree"]
        if node["type"] == "blob" and Path(node["path"]).suffix.lower() in SUPPORTED_EXTENSIONS
    }

    commits = gh_paginate(gh, f"/repos/{repo}/commits")[:COMMIT_CAP]
    issues_and_prs = gh_paginate(gh, f"/repos/{repo}/issues", state="all")
    pulls = gh_paginate(gh, f"/repos/{repo}/pulls", state="all")

    document_names: set[str] = set()
    if gh_get(gh, f"/repos/{repo}/readme").status_code == 200:
        document_names.add(f"{repo}/README.md")
    docs_dir = gh_get(gh, f"/repos/{repo}/contents/docs")
    if docs_dir.status_code == 200 and isinstance(docs_dir.json(), list):
        for entry in docs_dir.json():
            if entry.get("type") == "file" and entry["name"].endswith((".md", ".txt", ".rst")):
                document_names.add(f"{repo}/docs/{entry['name']}")

    return Expected(
        code_files=code_files,
        commit_names={f"{repo}/commit/{c['sha']}" for c in commits},
        document_names=document_names,
        issue_names={f"{repo}/issues/{i['number']}" for i in issues_and_prs if "pull_request" not in i},
        pr_names={f"{repo}/pull/{p['number']}" for p in pulls},
    )


def readme_terms(gh: httpx.Client, repo: str) -> list[str]:
    r = gh_get(gh, f"/repos/{repo}/readme")
    if r.status_code != 200:
        return []
    text = base64.b64decode(r.json()["content"]).decode("utf-8", errors="replace").lower()
    return [t for t in ("chess", "coordinate", "kids") if t in text]


def create_workspace(api: httpx.Client, stamp: str) -> tuple[int, int]:
    tenant = api.post("/api/tenants", json={"name": f"Connector E2E {stamp}"})
    tenant.raise_for_status()
    tenant_id = tenant.json()["id"]
    project = api.post(f"/api/tenants/{tenant_id}/projects", json={"name": "github-e2e"})
    project.raise_for_status()
    return tenant_id, project.json()["id"]


def seed_instance(tenant_id: int, project_id: int, repo: str, token: str) -> int:
    with SessionLocal() as db:
        inst = ConnectorInstance(
            tenant_id=tenant_id,
            project_id=project_id,
            connector_id="github",
            display_name=f"E2E {repo}",
            status="paused",
            auth_data_encrypted=encrypt_auth_data({"access_token": token}),
            config_json=json.dumps({"repos": [repo], "source_types": SOURCE_TYPES}),
            refresh_freq_seconds=86400,
        )
        db.add(inst)
        db.commit()
        return inst.id


def activate(instance_id: int) -> None:
    with SessionLocal() as db:
        inst = db.get(ConnectorInstance, instance_id)
        inst.status = "active"
        db.commit()


def trigger_and_wait(api: httpx.Client, instance_id: int, known_log_ids: set[int]) -> dict:
    r = api.post(f"/api/connectors/instances/{instance_id}/sync")
    if r.status_code == 409:
        print("    beat started the attempt first; following it")
    elif r.status_code != 200:
        raise RuntimeError(f"sync trigger returned {r.status_code}: {r.text[:300]}")
    deadline = time.monotonic() + SYNC_TIMEOUT_SECONDS
    last_message = None
    while time.monotonic() < deadline:
        logs = api.get(f"/api/connectors/instances/{instance_id}/logs").json()
        new = [log for log in logs if log["id"] not in known_log_ids]
        if new and new[0]["status"] != "running":
            return new[0]
        if new and new[0].get("status_message") != last_message:
            last_message = new[0].get("status_message")
            print(f"    running: {last_message}")
        time.sleep(3)
    raise TimeoutError(f"sync for instance {instance_id} did not finish in {SYNC_TIMEOUT_SECONDS}s")


def qdrant_post(path: str, body: dict) -> dict:
    settings = get_settings()
    url = f"{settings.qdrant_url.rstrip('/')}/collections/{settings.qdrant_collection}{path}"
    r = httpx.post(url, json=body, timeout=30)
    r.raise_for_status()
    return r.json()["result"]


def match(key: str, value: str) -> dict:
    return {"key": key, "match": {"value": value}}


def scroll_points(flt: dict) -> list[dict]:
    points: list[dict] = []
    offset = None
    while True:
        body: dict[str, Any] = {"filter": flt, "limit": 256, "with_payload": True, "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        result = qdrant_post("/points/scroll", body)
        points.extend(result["points"])
        offset = result.get("next_page_offset")
        if offset is None:
            return points


def workspace_filter(tenant_id: int, project_id: int) -> dict:
    return {"must": [match("tenant_id", str(tenant_id)), match("project_id", str(project_id))]}


def index_snapshot(tenant_id: int, project_id: int) -> tuple[list[dict], dict[str, set[str]], Counter]:
    points = scroll_points(workspace_filter(tenant_id, project_id))
    names: dict[str, set[str]] = defaultdict(set)
    counts: Counter = Counter()
    for p in points:
        payload = p.get("payload") or {}
        names[payload.get("source_type", "?")].add(payload.get("source_name", "?"))
        counts[payload.get("source_type", "?")] += 1
    return points, dict(names), counts


def db_counts(instance_id: int) -> dict[str, int]:
    with SessionLocal() as db:
        return {
            "instances": db.scalar(select(func.count()).where(ConnectorInstance.id == instance_id)),
            "sync_logs": db.scalar(select(func.count()).where(SyncLog.connector_instance_id == instance_id)),
            "sync_errors": db.scalar(
                select(func.count()).where(ConnectorSyncError.connector_instance_id == instance_id)
            ),
            "doc_batches": db.scalar(
                select(func.count()).where(ConnectorDocBatch.connector_instance_id == instance_id)
            ),
            "ledger_items": db.scalar(
                select(func.count()).where(ConnectorSyncItem.connector_instance_id == instance_id)
            ),
        }


def check_attempt(report: Report, label: str, log: dict, expected: Expected, instance_id: int) -> None:
    report.check(f"{label}: attempt completed", log["status"] == "completed", f"status={log['status']}")
    report.check(f"{label}: no error message", not log.get("error_message"), str(log.get("error_message") or ""))
    with SessionLocal() as db:
        row = db.get(SyncLog, log["id"])
        report.check(
            f"{label}: docs_fetched equals staged documents",
            row.docs_fetched == expected.staged_docs,
            f"docs_fetched={row.docs_fetched} expected={expected.staged_docs}",
        )
        report.check(
            f"{label}: every staged batch indexed",
            row.batches_queued == row.batches_done and row.failure_count == 0,
            f"queued={row.batches_queued} done={row.batches_done} failures={row.failure_count}",
        )
        inst = db.get(ConnectorInstance, instance_id)
        report.check(
            f"{label}: instance active with last_sync_at",
            inst.status == "active" and inst.last_sync_at is not None and not inst.error_message,
            f"status={inst.status} last_sync_at={inst.last_sync_at} error={inst.error_message}",
        )
    counts = db_counts(instance_id)
    report.check(f"{label}: no connector_sync_errors rows", counts["sync_errors"] == 0, str(counts["sync_errors"]))
    report.check(f"{label}: staged batches cleaned up", counts["doc_batches"] == 0, str(counts["doc_batches"]))


def check_index(
    report: Report, label: str, tenant_id: int, project_id: int, instance_id: int, repo: str, expected: Expected
) -> Counter:
    points, names, counts = index_snapshot(tenant_id, project_id)
    want = expected.by_type()
    report.check(
        f"{label}: indexed source types",
        set(names) == set(want),
        f"got={sorted(names)} expected={sorted(want)}",
    )
    for source_type, expected_names in want.items():
        got = names.get(source_type, set())
        report.check(
            f"{label}: {source_type} source names",
            got == expected_names,
            f"missing={sorted(expected_names - got)} extra={sorted(got - expected_names)}",
        )
    wrong_scope = [
        p["id"]
        for p in points
        if p["payload"].get("tenant_id") != str(tenant_id) or p["payload"].get("project_id") != str(project_id)
    ]
    code = [p["payload"] for p in points if p["payload"].get("source_type") == "source_code"]
    staged = [p["payload"] for p in points if p["payload"].get("source_type") != "source_code"]
    wrong_code = [
        p.get("source_name") for p in code if p.get("repo") != repo or p.get("repo_provider") != GITHUB_PROVIDER
    ]
    wrong_staged = [
        p.get("source_name")
        for p in staged
        if (p.get("metadata") or {}).get("repo") != repo
        or (p.get("metadata") or {}).get("connector_instance_id") != instance_id
    ]
    report.check(f"{label}: every point carries tenant and project", not wrong_scope, f"{len(wrong_scope)} wrong")
    report.check(f"{label}: code chunks carry repo and repo_provider={GITHUB_PROVIDER}", not wrong_code, f"wrong={wrong_code}")
    report.check(
        f"{label}: staged documents carry metadata.repo and connector_instance_id",
        not wrong_staged,
        f"wrong={wrong_staged}",
    )
    print(f"    chunk counts: {dict(counts)}")
    return counts


def check_isolation(report: Report, tenant_id: int, repo: str) -> None:
    leaked = scroll_points(
        {
            "should": [match("repo", repo), match("metadata.repo", repo)],
            "must_not": [match("tenant_id", str(tenant_id))],
        }
    )
    report.check("isolation: no points for the repo outside the E2E tenant", not leaked, f"{len(leaked)} found")


def check_worker_deliveries(report: Report, worker_log: Path, since_offset: int) -> None:
    text = worker_log.read_text(errors="replace")[since_offset:]
    received = Counter(re.findall(r"Task (app\.background\.tasks\.connector_\w+\.\w+)\[([0-9a-f-]+)\] received", text))
    if not received:
        report.check("worker: connector tasks observed in log", False, f"no connector tasks in {worker_log}")
        return
    duplicated = {f"{name}[{task_id[:8]}]": n for (name, task_id), n in received.items() if n > 1}
    by_task = Counter(name.rsplit(".", 1)[-1] for name, _ in received)
    report.check(
        "worker: each connector task id delivered once",
        not duplicated,
        f"tasks={dict(by_task)} duplicated={duplicated}",
    )


def run_chat(api: httpx.Client, tenant_id: int, project_id: int) -> dict:
    r = api.post(
        "/api/chat",
        json={"message": CHAT_QUESTION, "tenant_id": tenant_id, "project_id": project_id},
        timeout=httpx.Timeout(30.0, read=300.0),
    )
    out: dict[str, Any] = {"status": r.status_code, "answer": "", "citations": [], "errors": []}
    if r.status_code != 200:
        out["errors"].append(r.text[:500])
        return out
    parts: list[str] = []
    for line in r.text.split("\n"):
        if not line.startswith("data: "):
            continue
        try:
            event = json.loads(line[6:])
        except json.JSONDecodeError:
            continue
        etype, payload = event.get("type"), event.get("payload") or {}
        if etype == "token":
            parts.append(payload.get("text") or "")
        elif etype == "answer_reset":
            parts = []
        elif etype == "citation":
            out["citations"].append(payload)
        elif etype == "done" and payload.get("answer") and not parts:
            parts.append(str(payload["answer"]))
        elif etype == "error":
            out["errors"].append(str(payload.get("message") or payload))
    out["answer"] = "".join(parts).strip()
    return out


def check_chat(report: Report, api: httpx.Client, tenant_id: int, project_id: int, repo: str, terms: list[str]) -> None:
    result = run_chat(api, tenant_id, project_id)
    report.check("chat: HTTP 200 without error events", result["status"] == 200 and not result["errors"], str(result["errors"])[:300])
    cited = [
        c
        for c in result["citations"]
        if repo in json.dumps(c) or str(c.get("source_name", "")).endswith("README.md")
    ]
    report.check(
        "chat: cites evidence from the synced repo",
        bool(cited),
        f"{len(result['citations'])} citations: {[c.get('source_name') for c in result['citations']][:6]}",
    )
    answer = result["answer"].lower()
    hits = [t for t in terms if t in answer]
    report.check("chat: answer grounded in README terms", bool(hits), f"terms={terms} hits={hits}")
    print(f"    answer: {result['answer'][:400]!r}")


def cleanup(tenant_id: int, project_id: int) -> None:
    qdrant_post("/points/delete?wait=true", {"filter": workspace_filter(tenant_id, project_id)})
    with SessionLocal() as db:
        db.execute(delete(ConnectorInstance).where(ConnectorInstance.tenant_id == tenant_id))
        db.execute(delete(Project).where(Project.id == project_id))
        db.execute(delete(user_tenants).where(user_tenants.c.tenant_id == tenant_id))
        db.execute(delete(Tenant).where(Tenant.id == tenant_id))
        db.commit()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default="jeevan-vj/kids-chess-teacher")
    parser.add_argument("--worker-log", type=Path, default=None)
    parser.add_argument("--skip-chat", action="store_true")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()

    guard_dev_stack()
    token = os.getenv("GITHUB_E2E_TOKEN", "")
    if not token:
        sys.exit("Set GITHUB_E2E_TOKEN (for example GITHUB_E2E_TOKEN=\"$(gh auth token)\")")

    report = Report()
    gh = httpx.Client(
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, timeout=30
    )
    api = httpx.Client(base_url=API, timeout=30)
    worker_offset = args.worker_log.stat().st_size if args.worker_log else 0

    print(f"== Expectations for {args.repo} (from the GitHub API, before syncing)")
    expected = derive_expected(gh, args.repo)
    for source_type, names in expected.by_type().items():
        print(f"  {source_type}: {sorted(names)}")
    print(f"  staged documents per attempt: {expected.staged_docs}; issues={len(expected.issue_names)} prs={len(expected.pr_names)}")
    terms = readme_terms(gh, args.repo)

    stamp = time.strftime("%Y%m%d%H%M%S")
    tenant_id, project_id = create_workspace(api, stamp)
    instance_id = seed_instance(tenant_id, project_id, args.repo, token)
    print(f"== Workspace tenant={tenant_id} project={project_id} instance={instance_id}")

    try:
        print("== First sync")
        activate(instance_id)
        first = trigger_and_wait(api, instance_id, set())
        check_attempt(report, "sync 1", first, expected, instance_id)
        first_counts = check_index(report, "sync 1", tenant_id, project_id, instance_id, args.repo, expected)
        check_isolation(report, tenant_id, args.repo)
        ledger = db_counts(instance_id)["ledger_items"]
        report.check("sync 1: legacy adapter writes no ledger rows", ledger == 0, f"ledger_items={ledger}")

        if not args.skip_chat:
            print("== Scoped chat")
            check_chat(report, api, tenant_id, project_id, args.repo, terms)

        print("== Second sync (idempotence)")
        second = trigger_and_wait(api, instance_id, {first["id"]})
        check_attempt(report, "sync 2", second, expected, instance_id)
        second_counts = check_index(report, "sync 2", tenant_id, project_id, instance_id, args.repo, expected)
        report.check(
            "sync 2: chunk counts unchanged (no duplicates, no loss)",
            second_counts == first_counts,
            f"before={dict(first_counts)} after={dict(second_counts)}",
        )
        report.check("sync 2: exactly two attempts recorded", db_counts(instance_id)["sync_logs"] == 2)

        if args.worker_log:
            check_worker_deliveries(report, args.worker_log, worker_offset)

        print("== Delete instance")
        r = api.delete(f"/api/connectors/instances/{instance_id}")
        report.check("delete: API returns 200", r.status_code == 200, str(r.status_code))
        after = db_counts(instance_id)
        report.check(
            "delete: instance, attempts, errors and batches removed",
            after["instances"] == 0 and after["sync_logs"] == 0 and after["sync_errors"] == 0 and after["doc_batches"] == 0,
            str(after),
        )
        remaining = len(scroll_points(workspace_filter(tenant_id, project_id)))
        if remaining:
            report.gap(
                "delete: Qdrant evidence from the deleted connector stays retrievable",
                f"{remaining} points remain for tenant={tenant_id} project={project_id}",
            )
        else:
            report.check("delete: Qdrant evidence removed", True)
    finally:
        if args.keep:
            print(f"== Kept tenant={tenant_id} project={project_id}")
        else:
            cleanup(tenant_id, project_id)
            print(f"== Cleaned up tenant={tenant_id} project={project_id} and its points")

    passed = sum(1 for _, ok, _ in report.checks if ok)
    print(f"\n== {passed}/{len(report.checks)} checks passed, {len(report.gaps)} gaps")
    for name in report.failed:
        print(f"  FAILED: {name}")
    for name, detail in report.gaps:
        print(f"  GAP: {name} ({detail})")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
