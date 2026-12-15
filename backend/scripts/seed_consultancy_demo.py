"""Seed and check the Northline Digital consultancy demo on the isolated dev stack only.

Loads Alder Civic knowledge (known issues, KT, runbook, resolved ticket, Slack, email)
and, when GITHUB_E2E_TOKEN is set, a paused-then-activated GitHub connector for the
rates notice portal repo. `--check` does not write. It reports whether that memory is
indexed and, after approval, whether NL-3104 is linked to its resolution in the
context graph. Does not touch :8000, :5432, :6333, or :7687.

    GITHUB_E2E_TOKEN="$(gh auth token)" \\
      bash .cursor/skills/contexto-browser-verification/scripts/dev-env.sh \\
      python scripts/seed_consultancy_demo.py --repo OWNER/northline-rates-portal

    bash .cursor/skills/contexto-browser-verification/scripts/dev-env.sh \\
      python scripts/seed_consultancy_demo.py --check
    # after Resolve & Save to Memory:
    bash .cursor/skills/contexto-browser-verification/scripts/dev-env.sh \\
      python scripts/seed_consultancy_demo.py --check --expect-approval
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.connectors.crypto import encrypt_auth_data
from app.context_graph.store import get_context_graph_store
from app.models.db import ConnectorInstance, Project, SessionLocal, Tenant

MEMORY_DOCUMENTS = (
    "rates-known-issues.md",
    "kt-session-rates-billing.md",
    "rates-notice-runbook.md",
    "NL-2208-resolved-replay-window.md",
    "slack-nl-2208.md",
)
GITHUB_MARKERS = (
    ("github_issue", "issues/1"),
    ("github_issue", "issues/3"),
    ("github_pr", "pull/2"),
    ("source_code", "webhook_replay.py"),
)

API = os.getenv("E2E_API_BASE", "http://127.0.0.1:8100")
ROOT = Path(__file__).resolve().parent.parent.parent
DATA = ROOT / "data" / "northline-consultancy"
TENANT_NAME = "Alder Civic"
PROJECT_NAME = "Rates Notice Portal"
DISPLAY_NAME = "Northline rates-notice-portal"
SOURCE_TYPES = ["repository", "issues", "pull_requests", "commits", "readme"]
PERSONA = (
    "You are a Northline Digital consultant on the Alder Civic Rates Notice Portal. "
    "Answer only from cited evidence in this project. "
    "State the approved March 2026 change separately from any window the known-issues table requires for a new retry delay. "
    "The approved change is CHG-441, portal v2.4.1, WEBHOOK_REPLAY_WINDOW_SEC=300, incident NL-2208, provider retry 90 seconds. "
    "If the provider retry delay is 360 seconds, KI-017 requires WEBHOOK_REPLAY_WINDOW_SEC=420 and a new change record. Do not reuse CHG-441. "
    "Do not tell the contact centre to resend notices by hand. If evidence is missing, say so."
)
DOCUMENTS = [
    DATA / "alder-civic/rates-portal/knowledge/rates-known-issues.md",
    DATA / "alder-civic/rates-portal/knowledge/kt-session-rates-billing.md",
    DATA / "alder-civic/rates-portal/knowledge/rates-notice-runbook.md",
    DATA / "alder-civic/rates-portal/tickets/NL-2208-resolved-replay-window.md",
    DATA / "alder-civic/rates-portal/chat/slack-nl-2208.md",
]
EMAILS = [
    DATA / "alder-civic/rates-portal/email/nl-2208-chg-441.eml",
]


def _refuse_unless_dev() -> None:
    settings = get_settings()
    db_url = settings.database_url
    qdrant = settings.qdrant_url
    neo4j = settings.neo4j_uri
    if ":5433/" not in db_url or ":6334" not in qdrant or ":7688" not in neo4j:
        sys.exit(
            "Refusing to seed: database, Qdrant, and Neo4j must be the dev ports "
            f"(5433, 6334, 7688). Got db={db_url!r} qdrant={qdrant!r} neo4j={neo4j!r}"
        )
    if not API.rstrip("/").endswith(":8100"):
        sys.exit(f"Refusing to seed a non-dev API: {API}")


def _client() -> httpx.Client:
    return httpx.Client(base_url=API, timeout=180.0)


def _ensure_workspace(api: httpx.Client) -> tuple[int, int]:
    tenants = api.get("/api/tenants")
    tenants.raise_for_status()
    tenant = next((item for item in tenants.json() if item.get("name") == TENANT_NAME), None)
    if tenant is None:
        created = api.post("/api/tenants", json={"name": TENANT_NAME})
        created.raise_for_status()
        tenant = created.json()
        print(f"created tenant {tenant['id']}")
    else:
        print(f"using tenant {tenant['id']}")
    tenant_id = int(tenant["id"])

    projects = api.get(f"/api/tenants/{tenant_id}/projects")
    projects.raise_for_status()
    project = next((item for item in projects.json() if item.get("name") == PROJECT_NAME), None)
    if project is None:
        created = api.post(f"/api/tenants/{tenant_id}/projects", json={"name": PROJECT_NAME})
        created.raise_for_status()
        project = created.json()
        print(f"created project {project['id']}")
    else:
        print(f"using project {project['id']}")
    project_id = int(project["id"])

    patched = api.patch(
        f"/api/tenants/{tenant_id}/projects/{project_id}",
        json={"persona_prompt": PERSONA},
    )
    patched.raise_for_status()
    return tenant_id, project_id


def _wait_job(api: httpx.Client, job_id: int) -> dict:
    deadline = time.monotonic() + 180
    last = ""
    while time.monotonic() < deadline:
        response = api.get(f"/api/ingest/status/{job_id}")
        response.raise_for_status()
        body = response.json()
        if body.get("status") != last:
            last = str(body.get("status"))
            print(f"  job {job_id} {last}")
        if body.get("status") in {"completed", "failed"}:
            return body
        time.sleep(2)
    raise TimeoutError(f"ingest job {job_id} did not finish")


def _ingest_files(api: httpx.Client, tenant_id: int, project_id: int) -> list[dict]:
    results = []
    for path in DOCUMENTS:
        with path.open("rb") as handle:
            response = api.post(
                "/api/ingest/documents",
                data={"tenant_id": str(tenant_id), "project_id": str(project_id)},
                files={"file": (path.name, handle, "text/markdown")},
            )
        response.raise_for_status()
        body = _wait_job(api, int(response.json()["job_id"]))
        results.append({"file": path.name, "status": body.get("status")})
        if body.get("status") != "completed":
            raise RuntimeError(f"document ingest failed for {path.name}: {body}")
    for path in EMAILS:
        with path.open("rb") as handle:
            response = api.post(
                "/api/ingest/emails",
                data={"tenant_id": str(tenant_id), "project_id": str(project_id)},
                files={"file": (path.name, handle, "message/rfc822")},
            )
        response.raise_for_status()
        body = _wait_job(api, int(response.json()["job_id"]))
        results.append({"file": path.name, "status": body.get("status")})
        if body.get("status") != "completed":
            raise RuntimeError(f"email ingest failed for {path.name}: {body}")
    return results


def _seed_github(tenant_id: int, project_id: int, repo: str, token: str) -> int:
    config = json.dumps({"repos": [repo], "source_types": SOURCE_TYPES})
    encrypted = encrypt_auth_data({"access_token": token})
    with SessionLocal() as db:
        tenant = db.get(Tenant, tenant_id)
        project = db.scalar(select(Project).where(Project.id == project_id, Project.tenant_id == tenant_id))
        if tenant is None or tenant.name != TENANT_NAME or project is None:
            raise RuntimeError("workspace ids do not match Alder Civic / Rates Notice Portal")
        existing = db.scalar(
            select(ConnectorInstance).where(
                ConnectorInstance.tenant_id == tenant_id,
                ConnectorInstance.project_id == project_id,
                ConnectorInstance.connector_id == "github",
                ConnectorInstance.display_name == DISPLAY_NAME,
            )
        )
        if existing is None:
            existing = ConnectorInstance(
                tenant_id=tenant_id,
                project_id=project_id,
                connector_id="github",
                display_name=DISPLAY_NAME,
                status="paused",
                auth_data_encrypted=encrypted,
                config_json=config,
                refresh_freq_seconds=86400,
            )
            db.add(existing)
        else:
            existing.auth_data_encrypted = encrypted
            existing.config_json = config
            existing.status = "active"
        db.commit()
        return int(existing.id)


def _activate(instance_id: int) -> None:
    with SessionLocal() as db:
        instance = db.get(ConnectorInstance, instance_id)
        if instance is None or instance.tenant_id is None:
            raise RuntimeError(f"missing connector instance {instance_id}")
        instance.status = "active"
        db.commit()


def _sync(api: httpx.Client, instance_id: int) -> dict:
    before = {int(row["id"]) for row in api.get(f"/api/connectors/instances/{instance_id}/logs").json()}
    started = api.post(f"/api/connectors/instances/{instance_id}/sync")
    if started.status_code not in {200, 409}:
        raise RuntimeError(f"sync trigger returned {started.status_code}: {started.text[:300]}")
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        logs = api.get(f"/api/connectors/instances/{instance_id}/logs").json()
        fresh = [row for row in logs if int(row["id"]) not in before]
        if fresh and fresh[0]["status"] != "running":
            return fresh[0]
        time.sleep(3)
    raise TimeoutError(f"GitHub sync for instance {instance_id} did not finish")


def judge_consultancy_index(
    names_by_type: dict[str, set[str]],
    *,
    graph_resolved_by: bool,
    expect_approval: bool,
) -> dict:
    """Return pass/fail for indexed engagement memory and the approved NL-3104 link."""
    missing: list[str] = []
    documents = names_by_type.get("document") or set()
    for name in MEMORY_DOCUMENTS:
        if name not in documents:
            missing.append(name)
    if not names_by_type.get("email"):
        missing.append("email")
    for source_type, marker in GITHUB_MARKERS:
        names = names_by_type.get(source_type) or set()
        if not any(marker in name for name in names):
            missing.append(f"{source_type}:{marker}")

    has_resolution = bool(names_by_type.get("resolved_incident"))
    if has_resolution and graph_resolved_by:
        approval = "pass"
    elif not has_resolution and not graph_resolved_by:
        approval = "pending"
    else:
        approval = "fail"

    memory_pass = not missing
    approved = approval == "pass" or (approval == "pending" and not expect_approval)
    return {
        "ok": memory_pass and approved,
        "memory": {"pass": memory_pass, "missing": missing},
        "approval": {
            "status": approval,
            "resolved_incident": has_resolution,
            "graph_resolved_by": graph_resolved_by,
        },
    }


def _lookup_workspace(api: httpx.Client) -> tuple[int, int] | None:
    tenants = api.get("/api/tenants")
    tenants.raise_for_status()
    tenant = next((item for item in tenants.json() if item.get("name") == TENANT_NAME), None)
    if tenant is None:
        return None
    tenant_id = int(tenant["id"])
    projects = api.get(f"/api/tenants/{tenant_id}/projects")
    projects.raise_for_status()
    project = next((item for item in projects.json() if item.get("name") == PROJECT_NAME), None)
    if project is None:
        return None
    return tenant_id, int(project["id"])


def _index_names(tenant_id: int, project_id: int) -> dict[str, set[str]]:
    settings = get_settings()
    url = f"{settings.qdrant_url.rstrip('/')}/collections/{settings.qdrant_collection}/points/scroll"
    names: dict[str, set[str]] = {}
    offset = None
    while True:
        body: dict = {
            "filter": {
                "must": [
                    {"key": "tenant_id", "match": {"value": str(tenant_id)}},
                    {"key": "project_id", "match": {"value": str(project_id)}},
                ]
            },
            "limit": 256,
            "with_payload": ["source_type", "source_name"],
            "with_vector": False,
        }
        if offset is not None:
            body["offset"] = offset
        response = httpx.post(url, json=body, timeout=30)
        response.raise_for_status()
        result = response.json()["result"]
        for point in result.get("points") or []:
            payload = point.get("payload") or {}
            kind = str(payload.get("source_type") or "?")
            names.setdefault(kind, set()).add(str(payload.get("source_name") or ""))
        offset = result.get("next_page_offset")
        if offset is None:
            return names


def _graph_links_resolution(tenant_id: int, project_id: int) -> bool:
    hits = get_context_graph_store().traverse_evidence(
        tenant_id=tenant_id,
        project_id=project_id,
        seed_issue_keys=["NL-3104"],
        limit=20,
    )
    return any("RESOLVED_BY" in hit.path_rel_types for hit in hits)


def _run_check(*, expect_approval: bool) -> int:
    _refuse_unless_dev()
    with _client() as api:
        health = api.get("/health")
        health.raise_for_status()
        found = _lookup_workspace(api)
    if found is None:
        print(json.dumps({"ok": False, "error": "workspace_missing", "tenant": TENANT_NAME, "project": PROJECT_NAME}))
        return 1
    tenant_id, project_id = found
    graph_error = None
    try:
        graph_resolved_by = _graph_links_resolution(tenant_id, project_id)
    except Exception as exc:
        graph_resolved_by = False
        graph_error = type(exc).__name__
    result = judge_consultancy_index(
        _index_names(tenant_id, project_id),
        graph_resolved_by=graph_resolved_by,
        expect_approval=expect_approval,
    )
    result["tenant_id"] = tenant_id
    result["project_id"] = project_id
    if graph_error is not None:
        result["ok"] = False
        result["approval"]["status"] = "fail"
        result["approval"]["error"] = graph_error
    print(json.dumps(result))
    return 0 if result["ok"] else 1


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=os.getenv("NORTHLINE_DEMO_REPO", ""))
    parser.add_argument("--skip-github", action="store_true")
    parser.add_argument("--check", action="store_true", help="Assert indexed memory. Do not write.")
    parser.add_argument(
        "--expect-approval",
        action="store_true",
        help="With --check, fail until NL-3104 is approved and linked in the context graph.",
    )
    args = parser.parse_args()
    if args.check:
        sys.exit(_run_check(expect_approval=args.expect_approval))
    _refuse_unless_dev()

    token = os.getenv("GITHUB_E2E_TOKEN", "")
    with _client() as api:
        health = api.get("/health")
        health.raise_for_status()
        tenant_id, project_id = _ensure_workspace(api)
        ingested = _ingest_files(api, tenant_id, project_id)
        instance_id = None
        sync_log = None
        if args.repo and token and not args.skip_github:
            instance_id = _seed_github(tenant_id, project_id, args.repo, token)
            _activate(instance_id)
            sync_log = _sync(api, instance_id)
            print(f"github sync {sync_log.get('status')} items={sync_log.get('items_synced')}")
        elif args.repo and not token:
            print("GITHUB_E2E_TOKEN missing; knowledge loaded, GitHub connector skipped")

    summary = {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "tenant": TENANT_NAME,
        "project": PROJECT_NAME,
        "instance_id": instance_id,
        "repo": args.repo or None,
        "ingested": ingested,
        "sync_status": None if sync_log is None else sync_log.get("status"),
    }
    out = DATA / "dev-seed.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
