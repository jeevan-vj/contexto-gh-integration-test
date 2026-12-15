"""Fixture commands for browser checks of the connector UI on the dev stack (:3100 / :8100).

OAuth connectors cannot be created through the UI without a GitHub OAuth app, so the
browser check seeds a throwaway workspace and a paused GitHub instance here, drives the
UI, then asserts and cleans up here. Refuses to run unless the dev ports are set.

Run from backend/ with the dev env (see .cursor/skills/contexto-browser-verification):

    GITHUB_E2E_TOKEN="$(gh auth token)" python -m scripts.e2e_ui_fixture seed
    python -m scripts.e2e_ui_fixture activate INSTANCE_ID
    python -m scripts.e2e_ui_fixture count TENANT_ID PROJECT_ID
    python -m scripts.e2e_ui_fixture cleanup TENANT_ID PROJECT_ID
"""

import argparse
import json
import os
import sys
import time

import httpx
from sqlalchemy import func, select

from app.models.db import ChatSession, ConnectorInstance, SessionLocal, SyncLog, Tenant
from scripts.e2e_connector_github import (
    API,
    activate,
    cleanup,
    create_workspace,
    guard_dev_stack,
    qdrant_post,
    seed_instance,
    workspace_filter,
)


def cmd_seed(args: argparse.Namespace) -> dict:
    token = os.getenv("GITHUB_E2E_TOKEN", "")
    if not token:
        sys.exit('Set GITHUB_E2E_TOKEN (for example GITHUB_E2E_TOKEN="$(gh auth token)")')
    stamp = "UI-" + time.strftime("%Y%m%d%H%M%S")
    api = httpx.Client(base_url=API, timeout=30)
    tenant_id, project_id = create_workspace(api, stamp)
    instance_id = seed_instance(tenant_id, project_id, args.repo, token)
    return {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "instance_id": instance_id,
        "workspace": f"Connector E2E {stamp}",
        "project": "github-e2e",
        "repo": args.repo,
    }


def cmd_activate(args: argparse.Namespace) -> dict:
    activate(args.instance_id)
    return {"instance_id": args.instance_id, "status": "active"}


def cmd_count(args: argparse.Namespace) -> dict:
    points = qdrant_post("/points/count", {"filter": workspace_filter(args.tenant_id, args.project_id), "exact": True})
    with SessionLocal() as db:
        instances = db.scalar(
            select(func.count()).select_from(ConnectorInstance).where(ConnectorInstance.tenant_id == args.tenant_id)
        )
        sync_logs = db.scalar(
            select(func.count())
            .select_from(SyncLog)
            .join(ConnectorInstance, SyncLog.connector_instance_id == ConnectorInstance.id)
            .where(ConnectorInstance.tenant_id == args.tenant_id)
        )
        chat_sessions = db.scalar(
            select(func.count()).select_from(ChatSession).where(ChatSession.tenant_id == args.tenant_id)
        )
    return {
        "qdrant_points": points["count"],
        "connector_instances": instances,
        "sync_logs": sync_logs,
        "chat_sessions": chat_sessions,
    }


def cmd_cleanup(args: argparse.Namespace) -> dict:
    cleanup(args.tenant_id, args.project_id)
    with SessionLocal() as db:
        remaining = db.get(Tenant, args.tenant_id)
    return {"tenant_id": args.tenant_id, "removed": remaining is None}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    seed = sub.add_parser("seed", help="create a workspace and a paused GitHub instance")
    seed.add_argument("--repo", default="jeevan-vj/kids-chess-teacher")
    seed.set_defaults(handler=cmd_seed)

    act = sub.add_parser("activate", help="unpause an instance so the UI Sync button works")
    act.add_argument("instance_id", type=int)
    act.set_defaults(handler=cmd_activate)

    for name, handler, help_text in (
        ("count", cmd_count, "Qdrant points and DB rows for the workspace"),
        ("cleanup", cmd_cleanup, "delete the workspace, its rows and its points"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("tenant_id", type=int)
        p.add_argument("project_id", type=int)
        p.set_defaults(handler=handler)

    args = parser.parse_args()
    guard_dev_stack()
    print(json.dumps(args.handler(args)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
