#!/usr/bin/env python3
"""Minimum local GitHub webhook → automation smoke test.

Seeds a GitHub connector instance + triage automation for the ShopMax org
scenario tenant, then POSTs a signed issues.opened webhook (Jira stand-in).

Does NOT require ngrok or a live GitHub OAuth connection — incremental sync
to GitHub API may fail with the placeholder token; automation still runs.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

import httpx
from sqlalchemy import select

# Ensure backend package imports
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.connectors.crypto import encrypt_auth_data  # noqa: E402
from app.models.db import Automation, AutomationRun, ConnectorInstance, Project, SessionLocal, Tenant  # noqa: E402

BASE_URL = "http://localhost:8000"
REPO = "shopmax/checkout-platform-lab"
TENANT_NAME = "ShopMax Org Scenario"
PROJECT_NAME = "Checkout Platform"
AUTOMATION_NAME = "Local GH issue triage (min setup)"


def _load_webhook_secret() -> str:
    from app.config import get_settings

    secret = (get_settings().github_webhook_secret or "").strip()
    if not secret:
        raise SystemExit("GITHUB_WEBHOOK_SECRET is empty in settings")
    return secret


def _sign(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def ensure_connector_and_automation() -> tuple[int, int, int, int]:
    db = SessionLocal()
    try:
        tenant = db.scalar(select(Tenant).where(Tenant.name == TENANT_NAME))
        if not tenant:
            raise SystemExit(f"Tenant {TENANT_NAME!r} not found — run e2e_org_scenario ingest first")
        project = db.scalar(
            select(Project).where(Project.tenant_id == tenant.id, Project.name == PROJECT_NAME)
        )
        if not project:
            raise SystemExit(f"Project {PROJECT_NAME!r} not found")

        instance = db.scalar(
            select(ConnectorInstance).where(
                ConnectorInstance.tenant_id == tenant.id,
                ConnectorInstance.connector_id == "github",
                ConnectorInstance.display_name == "Local GH lab",
            )
        )
        if not instance:
            instance = ConnectorInstance(
                tenant_id=tenant.id,
                connector_id="github",
                display_name="Local GH lab",
                status="active",
                auth_data_encrypted=encrypt_auth_data(
                    {"access_token": "local-placeholder-token", "token_type": "bearer"}
                ),
            )
            instance.config = {
                "repos": [REPO],
                "source_types": ["issues"],
                "project_id": project.id,
            }
            db.add(instance)
            db.commit()
            db.refresh(instance)
            print(f"  ✓ created connector instance id={instance.id}")
        else:
            cfg = dict(instance.config or {})
            cfg["repos"] = [REPO]
            cfg["source_types"] = ["issues"]
            cfg["project_id"] = project.id
            instance.config = cfg
            instance.status = "active"
            db.commit()
            print(f"  ✓ reused connector instance id={instance.id}")

        automation = db.scalar(
            select(Automation).where(
                Automation.tenant_id == tenant.id,
                Automation.connector_instance_id == instance.id,
                Automation.name == AUTOMATION_NAME,
            )
        )
        if not automation:
            automation = Automation(
                tenant_id=tenant.id,
                project_id=project.id,
                connector_instance_id=instance.id,
                name=AUTOMATION_NAME,
                event_type="issues",
                agent_mode="triage",
                enabled=True,
            )
            automation.event_filter = {"action": "opened"}
            db.add(automation)
            db.commit()
            db.refresh(automation)
            print(f"  ✓ created automation id={automation.id}")
        else:
            automation.enabled = True
            automation.agent_mode = "triage"
            automation.event_type = "issues"
            automation.project_id = project.id
            automation.event_filter = {"action": "opened"}
            db.commit()
            print(f"  ✓ reused automation id={automation.id}")

        return tenant.id, project.id, instance.id, automation.id
    finally:
        db.close()


def build_payload() -> dict:
    return {
        "action": "opened",
        "issue": {
            "number": 912,
            "title": "prod: payment connection pool exhausted on canary after deploy 3.1.9",
            "state": "open",
            "body": (
                "Canary pods throw ConnectionError: Connection pool exhausted.\n"
                "Related: SHOP-8841 / PG-001. Pipeline checkout-deploy #4412 failed canary-health-gate.\n"
                "Expected successful payments in prod; actual Gateway timeout / pending.\n"
                "Config still has pool_size=10. Need triage against known issue PG-001."
            ),
            "user": {"login": "alex-support"},
            "labels": [{"name": "sev-2"}, {"name": "payments"}],
        },
        "repository": {"full_name": REPO},
        "sender": {"login": "alex-support"},
    }


def post_webhook(secret: str, payload: dict) -> dict:
    body = json.dumps(payload).encode()
    headers = {
        "Content-Type": "application/json",
        "X-GitHub-Event": "issues",
        "X-Hub-Signature-256": _sign(secret, body),
        "X-GitHub-Delivery": "local-min-setup-test-001",
    }
    with httpx.Client(timeout=30.0) as client:
        r = client.post(f"{BASE_URL}/api/webhooks/github", content=body, headers=headers)
    print(f"  webhook HTTP {r.status_code}: {r.text[:400]}")
    r.raise_for_status()
    return r.json()


def wait_for_run(automation_id: int, timeout_s: float = 180.0) -> AutomationRun | None:
    deadline = time.time() + timeout_s
    last: AutomationRun | None = None
    while time.time() < deadline:
        db = SessionLocal()
        try:
            last = db.scalar(
                select(AutomationRun)
                .where(AutomationRun.automation_id == automation_id)
                .order_by(AutomationRun.id.desc())
            )
            if last and last.status in {"completed", "failed"}:
                # detach fields
                db.expunge(last)
                return last
            status = last.status if last else "none"
            print(f"  … waiting for run (status={status})")
        finally:
            db.close()
        time.sleep(3.0)
    return last


def main() -> int:
    print("\n=== Min setup: GitHub issues webhook → triage automation ===\n")
    with httpx.Client(timeout=10.0) as client:
        h = client.get(f"{BASE_URL}/health")
        if h.status_code != 200:
            raise SystemExit("Backend not healthy")
        print("  ✓ backend healthy")

    secret = _load_webhook_secret()
    print("  ✓ webhook secret loaded")

    tenant_id, project_id, instance_id, automation_id = ensure_connector_and_automation()
    print(f"  tenant={tenant_id} project={project_id} instance={instance_id} automation={automation_id}")

    resp = post_webhook(secret, build_payload())
    if resp.get("status") != "accepted":
        print(f"  ✗ webhook not accepted: {resp}")
        return 1
    if int(resp.get("automation_dispatched_to") or 0) < 1:
        print(f"  ✗ no automation dispatched: {resp}")
        return 1
    print(f"  ✓ dispatched instances={resp.get('dispatched_to')} automations={resp.get('automation_dispatched_to')}")

    run = wait_for_run(automation_id, timeout_s=240.0)
    if not run:
        print("  ✗ no AutomationRun created (is Celery worker running?)")
        return 1

    print(f"  run id={run.id} status={run.status}")
    print(f"  trigger={run.trigger_summary}")
    if run.status != "completed":
        print(f"  ✗ failed: {run.error_message}")
        return 1

    output = run.output or {}
    answer = ((output.get("final_answer") or {}).get("answer") or "")[:500]
    citations = (output.get("final_answer") or {}).get("citations") or []
    print(f"  agent_mode={output.get('agent_mode')}")
    print(f"  citations={len(citations)}")
    print(f"  answer_preview={answer!r}")
    print("\n  ✓ PASS: webhook → automation triage completed\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
