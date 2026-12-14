"""Connector management API — catalog, OAuth, CRUD, webhook, and sync endpoints."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.automations.runner import event_filter_matches
from app.background.tasks.automation import run_automation, run_automation_background
from app.config import get_settings
from app.connectors.crypto import encrypt_auth_data
from app.connectors.registry import get_connector_def, list_connectors
from app.connectors.sync_lock import get_active_sync_log
from app.connectors.syncers import get_syncer
from app.logging import get_logger
from app.models.db import Automation, ConnectorInstance, SessionLocal, SyncLog, User
from app.models.schemas import (
    ConnectorCatalogOut,
    ConnectorConfigUpdate,
    ConnectorInstanceCreate,
    ConnectorInstanceOut,
    SyncLogOut,
    SyncStatusOut,
)
from app.security.oidc import create_connector_oauth_state, verify_connector_oauth_state
from app.security.rbac import INGEST_MINIMUM_ROLE, enforce_tenant_role
from app.security.tenant import enforce_tenant_access

router = APIRouter(prefix="/api/connectors", tags=["connectors"])
webhook_router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])
logger = get_logger(__name__)


def _require_connector_read(tenant_id: int, current_user: dict) -> None:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])


def _require_connector_write(tenant_id: int, current_user: dict) -> None:
    _require_connector_read(tenant_id, current_user)
    enforce_tenant_role(
        tenant_id=tenant_id,
        tenant_roles=current_user.get("tenant_roles", {}),
        minimum_role=INGEST_MINIMUM_ROLE,
    )


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


def _get_oauth_credentials(connector_id: str) -> tuple[str, str]:
    """Return (client_id, client_secret) for connector. Raises if not configured."""
    settings = get_settings()
    if connector_id == "github":
        cid, csec = settings.github_client_id, settings.github_client_secret
    elif connector_id == "slack":
        cid, csec = settings.slack_client_id, settings.slack_client_secret
    elif connector_id == "jira":
        cid, csec = settings.jira_client_id, settings.jira_client_secret
    elif connector_id == "confluence":
        cid, csec = settings.confluence_client_id, settings.confluence_client_secret
    elif connector_id in ("teams", "onenote"):
        cid, csec = settings.sharepoint_client_id, settings.sharepoint_client_secret
    else:
        raise HTTPException(status_code=400, detail=f"OAuth not supported for connector: {connector_id}")
    if not cid or not csec:
        raise HTTPException(status_code=500, detail=f"{connector_id.title()} OAuth is not configured")
    return cid, csec


@router.get("/catalog", response_model=list[ConnectorCatalogOut])
def list_catalog(
    category: str | None = None,
    search: str | None = None,
) -> list[ConnectorCatalogOut]:
    connectors = list_connectors(category=category, search=search)
    return [
        ConnectorCatalogOut(
            id=c.id,
            name=c.name,
            description=c.description,
            icon=c.icon,
            category=c.category,
            auth_type=c.auth_type,
            supported_sources=c.supported_sources,
            is_featured=c.is_featured,
            implemented=c.implemented,
        )
        for c in connectors
    ]


# ---------------------------------------------------------------------------
# OAuth flow
# ---------------------------------------------------------------------------


@router.get("/oauth/{connector_id}/authorize")
def oauth_authorize(
    connector_id: str,
    tenant_id: int,
    project_id: int | None = None,
    current_user: dict = Depends(get_current_user),
):
    """Generic OAuth authorize — returns authorize_url for any configured connector."""
    connector_def = get_connector_def(connector_id)
    if not connector_def or not connector_def.implemented:
        raise HTTPException(status_code=404, detail="Connector not found")
    if not connector_def.oauth_config:
        raise HTTPException(status_code=400, detail="Connector does not use OAuth")

    client_id, _ = _get_oauth_credentials(connector_id)
    settings = get_settings()
    redirect_uri = settings.connector_oauth_redirect_uri
    _require_connector_write(tenant_id, current_user)

    state_payload = create_connector_oauth_state(
        connector_id=connector_id,
        tenant_id=tenant_id,
        user_id=current_user["id"],
        project_id=project_id,
    )

    scopes = " ".join(connector_def.oauth_config.scopes)
    auth_url = connector_def.oauth_config.authorize_url

    if connector_id in ("jira", "confluence"):
        authorize_url = (
            f"{auth_url}"
            f"?audience=api.atlassian.com"
            f"&client_id={client_id}"
            f"&scope={scopes.replace(' ', '%20')}"
            f"&redirect_uri={redirect_uri}"
            f"&state={state_payload}"
            f"&response_type=code"
            f"&prompt=consent"
        )
    else:
        authorize_url = (
            f"{auth_url}"
            f"?client_id={client_id}"
            f"&redirect_uri={redirect_uri}"
            f"&scope={scopes}"
            f"&state={state_payload}"
        )

    return {"authorize_url": authorize_url}


@router.get("/oauth/callback")
async def oauth_callback(code: str, state: str, db: Session = Depends(get_db)):
    """Unified OAuth callback — routes to connector-specific token exchange."""
    settings = get_settings()
    redirect_uri = settings.connector_oauth_redirect_uri

    try:
        state_data = verify_connector_oauth_state(state)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid state parameter") from exc

    connector_id = state_data["connector_id"]
    tenant_id = state_data["tenant_id"]
    project_id = state_data.get("project_id")
    user_id = state_data["user_id"]
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid OAuth state user")
    enforce_tenant_access(tenant_id, [tenant.id for tenant in user.tenants])

    connector_def = get_connector_def(connector_id)
    if not connector_def or not connector_def.oauth_config:
        raise HTTPException(status_code=500, detail="Connector not found")

    client_id, client_secret = _get_oauth_credentials(connector_id)

    token_data: dict
    async with httpx.AsyncClient() as client:
        if connector_id in ("jira", "confluence"):
            resp = await client.post(
                connector_def.oauth_config.token_url,
                json={
                    "grant_type": "authorization_code",
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
                headers={"Accept": "application/json", "Content-Type": "application/json"},
            )
        else:
            resp = await client.post(
                connector_def.oauth_config.token_url,
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
                headers={"Accept": "application/json"},
            )

        if resp.status_code != 200:
            logger.error("oauth_token_exchange_failed", connector_id=connector_id, status=resp.status_code, body=resp.text[:300])
            raise HTTPException(status_code=400, detail="Failed to exchange OAuth code")

        token_data = resp.json()

    access_token = token_data.get("access_token")
    if not access_token:
        raise HTTPException(status_code=400, detail=f"No access token: {token_data.get('error', 'unknown')}")

    display_name, default_config = await _fetch_display_name_and_default_config(
        connector_id, access_token, token_data
    )

    auth_payload = {"access_token": access_token, "token_type": token_data.get("token_type", "bearer")}
    if "refresh_token" in token_data:
        auth_payload["refresh_token"] = token_data["refresh_token"]
    encrypted = encrypt_auth_data(auth_payload)

    instance = ConnectorInstance(
        tenant_id=tenant_id,
        project_id=project_id,
        connector_id=connector_id,
        display_name=display_name,
        status="active",
        auth_data_encrypted=encrypted,
        config_json=json.dumps(default_config),
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)

    logger.info("connector_created", connector_id=connector_id, instance_id=instance.id, tenant_id=tenant_id)

    from fastapi.responses import RedirectResponse  # noqa: PLC0415

    return RedirectResponse(
        url=f"{settings.frontend_base_url}/dashboard/connectors?connected={connector_id}&instance_id={instance.id}",
        status_code=302,
    )


async def _fetch_display_name_and_default_config(
    connector_id: str, access_token: str, token_data: dict
) -> tuple[str, dict]:
    """Fetch user/team display name and return default config for new instance."""
    if connector_id == "github":
        async with httpx.AsyncClient() as client:
            r = await client.get(
                "https://api.github.com/user",
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"},
            )
        user = r.json() if r.status_code == 200 else {}
        return user.get("login", "GitHub User"), {
            "repos": [],
            "source_types": ["repository", "issues", "pull_requests", "wiki", "discussions", "readme"],
        }

    if connector_id == "slack":
        async with httpx.AsyncClient() as client:
            r = await client.get(
                "https://slack.com/api/auth.test",
                headers={"Authorization": f"Bearer {access_token}"},
            )
        data = r.json() if r.status_code == 200 else {}
        team = data.get("team") or {}
        team_name = team.get("name", "Workspace") if isinstance(team, dict) else str(team)
        return f"Slack — {team_name}", {"channels": []}

    if connector_id in ("jira", "confluence"):
        return f"{connector_id.title()} Workspace", {"spaces": [], "projects": [], "base_url": ""}

    if connector_id == "teams":
        return "Microsoft Teams", {"auth_mode": "delegated", "teams_channels": []}

    if connector_id == "onenote":
        return "OneNote", {"auth_mode": "delegated", "onenote_sections": []}

    return "Connected", {}


# ---------------------------------------------------------------------------
# Instance CRUD
# ---------------------------------------------------------------------------


def _instance_to_out(inst: ConnectorInstance) -> ConnectorInstanceOut:
    return ConnectorInstanceOut(
        id=inst.id,
        tenant_id=inst.tenant_id,
        project_id=inst.project_id,
        connector_id=inst.connector_id,
        display_name=inst.display_name,
        status=inst.status,
        config=inst.config,
        last_sync_at=inst.last_sync_at,
        created_at=inst.created_at,
        updated_at=inst.updated_at,
        error_message=inst.error_message,
    )


@router.post("/instances", response_model=ConnectorInstanceOut)
def create_instance(
    payload: ConnectorInstanceCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConnectorInstanceOut:
    _require_connector_write(payload.tenant_id, current_user)

    connector_def = get_connector_def(payload.connector_id)
    if not connector_def or not connector_def.implemented:
        raise HTTPException(status_code=404, detail="Connector not found")
    if connector_def.auth_type not in {"token", "api_key"}:
        raise HTTPException(status_code=400, detail=f"Connector requires {connector_def.auth_type} auth flow")

    auth_payload = dict(payload.credentials or {})
    if payload.token:
        auth_payload["access_token"] = payload.token
        auth_payload.setdefault("token_type", "bearer")
    if payload.api_key:
        auth_payload["api_key"] = payload.api_key
    if not auth_payload:
        raise HTTPException(status_code=422, detail="token, api_key, or credentials must be provided")

    encrypted = encrypt_auth_data(auth_payload)
    display_name = (payload.display_name or "").strip() or f"{connector_def.name} Connection"
    instance = ConnectorInstance(
        tenant_id=payload.tenant_id,
        project_id=payload.project_id,
        connector_id=payload.connector_id,
        display_name=display_name,
        status="active",
        auth_data_encrypted=encrypted,
        config_json=json.dumps(payload.config or {}),
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)
    return _instance_to_out(instance)


@router.get("/instances", response_model=list[ConnectorInstanceOut])
def list_instances(
    tenant_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConnectorInstanceOut]:
    _require_connector_read(tenant_id, current_user)
    instances = db.scalars(
        select(ConnectorInstance)
        .where(ConnectorInstance.tenant_id == tenant_id)
        .order_by(ConnectorInstance.created_at.desc())
    ).all()
    return [_instance_to_out(i) for i in instances]


@router.get("/instances/{instance_id}", response_model=ConnectorInstanceOut)
def get_instance(
    instance_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConnectorInstanceOut:
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst:
        raise HTTPException(status_code=404, detail="Connector instance not found")
    _require_connector_read(inst.tenant_id, current_user)
    return _instance_to_out(inst)


@router.patch("/instances/{instance_id}", response_model=ConnectorInstanceOut)
def update_instance(
    instance_id: int,
    payload: ConnectorConfigUpdate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConnectorInstanceOut:
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst:
        raise HTTPException(status_code=404, detail="Connector instance not found")
    _require_connector_write(inst.tenant_id, current_user)

    cfg = inst.config
    if payload.repos is not None:
        cfg["repos"] = payload.repos
    if payload.source_types is not None:
        cfg["source_types"] = payload.source_types
    if payload.channels is not None:
        cfg["channels"] = payload.channels
    if payload.spaces is not None:
        cfg["spaces"] = payload.spaces
    if payload.projects is not None:
        cfg["projects"] = payload.projects
    if payload.sites is not None:
        cfg["sites"] = payload.sites
    if payload.libraries is not None:
        cfg["libraries"] = payload.libraries
    if payload.teams_channels is not None:
        cfg["teams_channels"] = payload.teams_channels
        cfg["auth_mode"] = "delegated"
    if payload.onenote_sections is not None:
        cfg["onenote_sections"] = payload.onenote_sections
        cfg["auth_mode"] = "delegated"
    if payload.organization is not None:
        cfg["organization"] = payload.organization
    if payload.base_url is not None:
        cfg["base_url"] = payload.base_url
    if payload.enabled is not None:
        inst.status = "active" if payload.enabled else "paused"

    inst.config = cfg
    db.commit()
    db.refresh(inst)
    return _instance_to_out(inst)


@router.delete("/instances/{instance_id}")
def delete_instance(
    instance_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst:
        raise HTTPException(status_code=404, detail="Connector instance not found")
    _require_connector_write(inst.tenant_id, current_user)

    db.delete(inst)
    db.commit()
    logger.info("connector_deleted", instance_id=instance_id)
    return {"status": "deleted"}


# ---------------------------------------------------------------------------
# Sync trigger
# ---------------------------------------------------------------------------


def _run_sync_background(instance_id: int) -> None:
    """Run sync in a background thread with its own DB session."""
    db = SessionLocal()
    log = None
    inst = None
    try:
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        if not inst or inst.status != "active":
            return

        log = SyncLog(
            connector_instance_id=inst.id,
            sync_type="full",
            status="running",
            status_message="Starting sync...",
            started_at=datetime.now(UTC),
        )
        db.add(log)
        db.commit()
        db.refresh(log)

        sync_log_id = log.id
        _last_progress_time = [0.0]

        def on_progress(message: str, items_so_far: int) -> None:
            """Write progress to DB so the frontend can poll it (throttled to every 3s)."""
            import time  # noqa: PLC0415
            now = time.time()
            if now - _last_progress_time[0] < 3.0:
                return
            _last_progress_time[0] = now
            try:
                progress_log = db.scalar(select(SyncLog).where(SyncLog.id == sync_log_id))
                if progress_log:
                    progress_log.status_message = message[:512]
                    progress_log.items_synced = items_so_far
                    db.commit()
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass

        syncer = get_syncer(inst)
        syncer._on_progress = on_progress
        result = asyncio.run(syncer.sync())

        log = db.scalar(select(SyncLog).where(SyncLog.id == sync_log_id))
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        log.status = "completed" if not result.errors else "completed_with_errors"
        log.items_synced = result.items_synced
        log.status_message = f"Done — {result.items_synced} items indexed"
        log.error_message = "; ".join(result.errors[:3]) if result.errors else None
        log.completed_at = datetime.now(UTC)
        inst.last_sync_at = datetime.now(UTC)
        inst.error_message = log.error_message
        db.commit()

        logger.info("sync_completed", instance_id=instance_id, items=result.items_synced, errors=len(result.errors))
    except Exception as exc:
        logger.exception("sync_failed", instance_id=instance_id)
        try:
            if log:
                log = db.scalar(select(SyncLog).where(SyncLog.id == log.id))
                if log:
                    log.status = "failed"
                    log.status_message = f"Failed: {str(exc)[:200]}"
                    log.error_message = str(exc)[:500]
                    log.completed_at = datetime.now(UTC)
            if inst:
                inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
                if inst:
                    inst.status = "error"
                    inst.error_message = str(exc)[:500]
            db.commit()
        except Exception:
            pass
    finally:
        db.close()


@router.post("/instances/{instance_id}/sync")
def trigger_sync(
    instance_id: int,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst:
        raise HTTPException(status_code=404, detail="Connector instance not found")
    _require_connector_write(inst.tenant_id, current_user)

    if inst.status not in ("active", "error"):
        raise HTTPException(status_code=400, detail=f"Cannot sync instance in '{inst.status}' state")

    active = get_active_sync_log(db, instance_id)
    if active is not None:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Sync already in progress",
                "sync_log_id": active.id,
                "status_message": active.status_message,
            },
        )

    settings = get_settings()
    if settings.use_celery:
        try:
            from app.background.tasks.connector_sync import sync_connector_instance  # noqa: PLC0415

            sync_connector_instance.delay(instance_id)
        except Exception as e:
            logger.warning("celery_enqueue_failed_fallback", error=str(e))
            background_tasks.add_task(_run_sync_background, instance_id)
    else:
        background_tasks.add_task(_run_sync_background, instance_id)
    return {"status": "sync_started", "instance_id": instance_id}


# ---------------------------------------------------------------------------
# Sync logs
# ---------------------------------------------------------------------------


@router.get("/instances/{instance_id}/logs", response_model=list[SyncLogOut])
def list_sync_logs(
    instance_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SyncLogOut]:
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst:
        raise HTTPException(status_code=404, detail="Connector instance not found")
    _require_connector_read(inst.tenant_id, current_user)

    logs = db.scalars(
        select(SyncLog)
        .where(SyncLog.connector_instance_id == instance_id)
        .order_by(SyncLog.started_at.desc())
        .limit(50)
    ).all()
    return [SyncLogOut.model_validate(l) for l in logs]


# ---------------------------------------------------------------------------
# Live sync status (for polling)
# ---------------------------------------------------------------------------


@router.get("/instances/{instance_id}/status", response_model=SyncStatusOut)
def get_sync_status(
    instance_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SyncStatusOut:
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst:
        raise HTTPException(status_code=404, detail="Connector instance not found")
    _require_connector_read(inst.tenant_id, current_user)

    active_log = db.scalar(
        select(SyncLog)
        .where(SyncLog.connector_instance_id == instance_id, SyncLog.status == "running")
        .order_by(SyncLog.started_at.desc())
    )

    if not active_log:
        return SyncStatusOut(is_syncing=False)

    if active_log.started_at:
        now = datetime.now(UTC)
        started = active_log.started_at.replace(tzinfo=UTC) if active_log.started_at.tzinfo is None else active_log.started_at
        elapsed = int((now - started).total_seconds())
    else:
        elapsed = None

    return SyncStatusOut(
        is_syncing=True,
        sync_log_id=active_log.id,
        status_message=active_log.status_message,
        items_synced=active_log.items_synced,
        started_at=active_log.started_at,
        elapsed_seconds=elapsed,
    )


# ---------------------------------------------------------------------------
# Connector-specific proxies (for setup wizard)
# ---------------------------------------------------------------------------


@router.get("/instances/{instance_id}/repos")
async def list_github_repos(
    instance_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst or inst.connector_id != "github":
        raise HTTPException(status_code=404, detail="GitHub connector instance not found")
    _require_connector_read(inst.tenant_id, current_user)

    from app.connectors.crypto import decrypt_auth_data  # noqa: PLC0415

    auth = decrypt_auth_data(inst.auth_data_encrypted)
    token = auth.get("access_token", "")

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(
            "https://api.github.com/user/repos",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
            params={"per_page": "100", "sort": "updated"},
        )
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail="Failed to fetch repos from GitHub")

    repos = resp.json()
    return [
        {
            "full_name": r["full_name"],
            "name": r["name"],
            "description": r.get("description") or "",
            "private": r["private"],
            "html_url": r["html_url"],
            "language": r.get("language"),
            "updated_at": r.get("updated_at"),
        }
        for r in repos
    ]


@router.get("/instances/{instance_id}/channels")
async def list_slack_channels(
    instance_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst or inst.connector_id != "slack":
        raise HTTPException(status_code=404, detail="Slack connector instance not found")
    _require_connector_read(inst.tenant_id, current_user)

    from app.connectors.crypto import decrypt_auth_data  # noqa: PLC0415

    auth = decrypt_auth_data(inst.auth_data_encrypted)
    token = auth.get("access_token", "")

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(
            "https://slack.com/api/conversations.list",
            headers={"Authorization": f"Bearer {token}"},
            params={"types": "public_channel,private_channel", "limit": 200, "exclude_archived": "true"},
        )
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail="Failed to fetch channels from Slack")
    data = resp.json()
    if not data.get("ok"):
        raise HTTPException(status_code=502, detail=data.get("error", "Slack API error"))

    channels = data.get("channels", [])
    return [
        {
            "id": c["id"],
            "name": c["name"],
            "is_private": c.get("is_private", False),
            "num_members": c.get("num_members", 0),
        }
        for c in channels
    ]


@router.get("/instances/{instance_id}/spaces")
async def list_confluence_spaces(
    instance_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst or inst.connector_id != "confluence":
        raise HTTPException(status_code=404, detail="Confluence connector instance not found")
    _require_connector_read(inst.tenant_id, current_user)

    from app.connectors.crypto import decrypt_auth_data  # noqa: PLC0415

    auth = decrypt_auth_data(inst.auth_data_encrypted)
    token = auth.get("access_token", "")
    base_url = (inst.config.get("base_url") or "").rstrip("/")
    if not base_url:
        raise HTTPException(status_code=400, detail="Confluence base_url not configured")

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(
            f"{base_url}/rest/api/space",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            params={"limit": 100},
        )
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail="Failed to fetch spaces from Confluence")
    data = resp.json()
    spaces = data if isinstance(data, list) else data.get("results", [])
    return [
        {"key": s.get("key", ""), "name": s.get("name", ""), "type": s.get("type", "")}
        for s in spaces
    ]


@router.get("/instances/{instance_id}/projects")
async def list_jira_projects(
    instance_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst or inst.connector_id != "jira":
        raise HTTPException(status_code=404, detail="Jira connector instance not found")
    _require_connector_read(inst.tenant_id, current_user)

    from app.connectors.crypto import decrypt_auth_data  # noqa: PLC0415

    auth = decrypt_auth_data(inst.auth_data_encrypted)
    token = auth.get("access_token", "")
    base_url = (inst.config.get("base_url") or "").rstrip("/")
    if not base_url:
        raise HTTPException(status_code=400, detail="Jira base_url not configured")

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(
            f"{base_url}/rest/api/3/project",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail="Failed to fetch projects from Jira")
    projects = resp.json()
    return [
        {"key": p.get("key", ""), "name": p.get("name", ""), "id": p.get("id", "")}
        for p in projects
    ]


@router.get("/instances/{instance_id}/sites")
async def list_sharepoint_sites(
    instance_id: int,
    search: str | None = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst or inst.connector_id != "sharepoint":
        raise HTTPException(status_code=404, detail="SharePoint connector instance not found")
    _require_connector_read(inst.tenant_id, current_user)

    from app.connectors.graph.auth import acquire_graph_token_for_instance  # noqa: PLC0415
    from app.connectors.graph.client import GraphClient  # noqa: PLC0415

    token = await acquire_graph_token_for_instance(inst)
    graph = GraphClient(token=token)
    params = {"search": search} if search else None
    data = await graph.get_json("/sites", params=params)
    return [
        {
            "id": s.get("id"),
            "name": s.get("displayName") or s.get("name"),
            "web_url": s.get("webUrl"),
        }
        for s in data.get("value", [])
    ]


@router.get("/instances/{instance_id}/libraries")
async def list_sharepoint_libraries(
    instance_id: int,
    site_id: str,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst or inst.connector_id != "sharepoint":
        raise HTTPException(status_code=404, detail="SharePoint connector instance not found")
    _require_connector_read(inst.tenant_id, current_user)

    from app.connectors.graph.auth import acquire_graph_token_for_instance  # noqa: PLC0415
    from app.connectors.graph.client import GraphClient  # noqa: PLC0415

    token = await acquire_graph_token_for_instance(inst)
    graph = GraphClient(token=token)
    data = await graph.get_json(f"/sites/{site_id}/drives")
    return [{"id": d.get("id"), "name": d.get("name"), "web_url": d.get("webUrl")} for d in data.get("value", [])]


@router.get("/instances/{instance_id}/teams-channels")
async def list_teams_channels(
    instance_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst or inst.connector_id != "teams":
        raise HTTPException(status_code=404, detail="Teams connector instance not found")
    _require_connector_read(inst.tenant_id, current_user)

    from app.connectors.graph.auth import acquire_graph_token_for_instance  # noqa: PLC0415
    from app.connectors.graph.client import GraphClient  # noqa: PLC0415

    token = await acquire_graph_token_for_instance(inst)
    graph = GraphClient(token=token)
    results: list[dict] = []
    async for team in graph.paginate("/me/joinedTeams"):
        team_id = str(team.get("id") or "")
        if not team_id:
            continue
        channels_data = await graph.get_json(f"/teams/{team_id}/channels")
        for channel in channels_data.get("value", []):
            if channel.get("membershipType") != "standard":
                continue
            results.append(
                {
                    "team_id": team_id,
                    "team_name": team.get("displayName"),
                    "channel_id": channel.get("id"),
                    "channel_name": channel.get("displayName"),
                }
            )
    return results


@router.get("/instances/{instance_id}/onenote-sections")
async def list_onenote_sections(
    instance_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if not inst or inst.connector_id != "onenote":
        raise HTTPException(status_code=404, detail="OneNote connector instance not found")
    _require_connector_read(inst.tenant_id, current_user)

    from app.connectors.graph.auth import acquire_graph_token_for_instance  # noqa: PLC0415
    from app.connectors.graph.client import GraphClient  # noqa: PLC0415

    token = await acquire_graph_token_for_instance(inst)
    graph = GraphClient(token=token)
    results: list[dict] = []
    notebooks = await graph.get_json("/me/onenote/notebooks")
    for notebook in notebooks.get("value", []):
        notebook_id = str(notebook.get("id") or "")
        if not notebook_id:
            continue
        sections = await graph.get_json(f"/me/onenote/notebooks/{notebook_id}/sections")
        for section in sections.get("value", []):
            results.append(
                {
                    "owner": "me",
                    "notebook_id": notebook_id,
                    "notebook_name": notebook.get("displayName"),
                    "section_id": section.get("id"),
                    "section_name": section.get("displayName"),
                }
            )
    return results


# ---------------------------------------------------------------------------
# GitHub webhook receiver
# ---------------------------------------------------------------------------


def _verify_github_signature(payload_body: bytes, signature_header: str | None, secret: str) -> bool:
    if not signature_header:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), payload_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def _verify_jira_signature(payload_body: bytes, signature_header: str | None, secret: str) -> bool:
    if not signature_header:
        return False
    expected = hmac.new(secret.encode(), payload_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def _enforce_webhook_signature(
    *,
    payload_body: bytes,
    signature_header: str | None,
    secret: str,
    provider: str,
    verifier: Callable[[bytes, str | None, str], bool],
    app_env: str,
) -> None:
    if not secret:
        if app_env != "local":
            raise HTTPException(status_code=503, detail=f"{provider} webhook secret is not configured")
        logger.warning("webhook_signature_verification_disabled_local", provider=provider)
        return
    if not verifier(payload_body, signature_header, secret):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")


def _run_webhook_sync(instance_id: int, event_type: str, payload: dict) -> None:
    """Handle webhook event in background thread."""
    db = SessionLocal()
    try:
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        if not inst or inst.status != "active":
            return

        log = SyncLog(
            connector_instance_id=inst.id,
            sync_type="webhook",
            status="running",
            started_at=datetime.now(UTC),
        )
        db.add(log)
        db.commit()
        db.refresh(log)

        syncer = get_syncer(inst)
        result = asyncio.run(syncer.sync_incremental(event_type, payload))

        log.status = "completed"
        log.items_synced = result.items_synced
        log.completed_at = datetime.now(UTC)
        inst.last_sync_at = datetime.now(UTC)
        db.commit()
    except Exception as exc:
        logger.exception("webhook_sync_failed", instance_id=instance_id, event_type=event_type)
        try:
            log.status = "failed"
            log.error_message = str(exc)[:500]
            log.completed_at = datetime.now(UTC)
            db.commit()
        except Exception:
            pass
    finally:
        db.close()


@webhook_router.post("/github")
async def github_webhook(request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    settings = get_settings()
    body = await request.body()
    sig = request.headers.get("X-Hub-Signature-256")
    _enforce_webhook_signature(
        payload_body=body,
        signature_header=sig,
        secret=settings.github_webhook_secret,
        provider="github",
        verifier=_verify_github_signature,
        app_env=settings.app_env,
    )

    event_type = request.headers.get("X-GitHub-Event", "")
    payload = json.loads(body)

    repo_name = payload.get("repository", {}).get("full_name", "")
    if not repo_name:
        return {"status": "ignored", "reason": "no repository"}

    instances = db.scalars(
        select(ConnectorInstance)
        .where(ConnectorInstance.connector_id == "github", ConnectorInstance.status == "active")
    ).all()

    matched = [i for i in instances if repo_name in i.config.get("repos", [])]
    if not matched:
        return {"status": "ignored", "reason": "no matching connector instance"}

    settings = get_settings()
    if settings.use_celery:
        try:
            from app.background.tasks.connector_sync import sync_connector_incremental  # noqa: PLC0415

            for inst in matched:
                sync_connector_incremental.delay(inst.id, event_type, payload)
        except Exception as e:
            logger.warning("celery_webhook_enqueue_failed_fallback", error=str(e))
            for inst in matched:
                background_tasks.add_task(_run_webhook_sync, inst.id, event_type, payload)
    else:
        for inst in matched:
            background_tasks.add_task(_run_webhook_sync, inst.id, event_type, payload)

    matched_ids = [inst.id for inst in matched]
    automations = db.scalars(
        select(Automation).where(
            Automation.enabled.is_(True),
            Automation.event_type == event_type,
            Automation.connector_instance_id.in_(matched_ids),
        )
    ).all()
    matched_automations = [automation for automation in automations if event_filter_matches(automation.event_filter, payload)]

    if matched_automations:
        if settings.use_celery:
            try:
                for automation in matched_automations:
                    run_automation.delay(automation.id, event_type, payload)
            except Exception as e:
                logger.warning("celery_automation_enqueue_failed_fallback", error=str(e))
                for automation in matched_automations:
                    background_tasks.add_task(run_automation_background, automation.id, event_type, payload)
        else:
            for automation in matched_automations:
                background_tasks.add_task(run_automation_background, automation.id, event_type, payload)

    logger.info(
        "webhook_dispatched",
        event_type=event_type,
        repo=repo_name,
        instances=len(matched),
        automations=len(matched_automations),
    )
    return {
        "status": "accepted",
        "event": event_type,
        "dispatched_to": len(matched),
        "automation_dispatched_to": len(matched_automations),
    }


@webhook_router.post("/jira")
async def jira_webhook(request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    settings = get_settings()
    body = await request.body()
    sig = request.headers.get("X-Jira-Signature")
    _enforce_webhook_signature(
        payload_body=body,
        signature_header=sig,
        secret=settings.jira_webhook_secret,
        provider="jira",
        verifier=_verify_jira_signature,
        app_env=settings.app_env,
    )

    payload = json.loads(body)
    event_type = str(request.headers.get("X-Jira-Event") or payload.get("webhookEvent") or "").strip()
    if not event_type:
        return {"status": "ignored", "reason": "no event type"}

    project_key = str(((payload.get("issue") or {}).get("fields") or {}).get("project", {}).get("key") or "").strip()
    if not project_key:
        return {"status": "ignored", "reason": "no issue project key"}

    instances = db.scalars(
        select(ConnectorInstance)
        .where(ConnectorInstance.connector_id == "jira", ConnectorInstance.status == "active")
    ).all()

    matched = []
    for instance in instances:
        configured_projects = [str(p).strip() for p in (instance.config.get("projects") or []) if str(p).strip()]
        if not configured_projects or project_key in configured_projects:
            matched.append(instance)
    if not matched:
        return {"status": "ignored", "reason": "no matching connector instance"}

    if settings.use_celery:
        try:
            from app.background.tasks.connector_sync import sync_connector_incremental  # noqa: PLC0415

            for inst in matched:
                sync_connector_incremental.delay(inst.id, event_type, payload)
        except Exception as e:
            logger.warning("celery_webhook_enqueue_failed_fallback", error=str(e))
            for inst in matched:
                background_tasks.add_task(_run_webhook_sync, inst.id, event_type, payload)
    else:
        for inst in matched:
            background_tasks.add_task(_run_webhook_sync, inst.id, event_type, payload)

    matched_ids = [inst.id for inst in matched]
    automations = db.scalars(
        select(Automation).where(
            Automation.enabled.is_(True),
            Automation.event_type == event_type,
            Automation.connector_instance_id.in_(matched_ids),
        )
    ).all()
    matched_automations = [automation for automation in automations if event_filter_matches(automation.event_filter, payload)]

    if matched_automations:
        if settings.use_celery:
            try:
                for automation in matched_automations:
                    run_automation.delay(automation.id, event_type, payload)
            except Exception as e:
                logger.warning("celery_automation_enqueue_failed_fallback", error=str(e))
                for automation in matched_automations:
                    background_tasks.add_task(run_automation_background, automation.id, event_type, payload)
        else:
            for automation in matched_automations:
                background_tasks.add_task(run_automation_background, automation.id, event_type, payload)

    logger.info(
        "jira_webhook_dispatched",
        event_type=event_type,
        project_key=project_key,
        instances=len(matched),
        automations=len(matched_automations),
    )
    return {
        "status": "accepted",
        "event": event_type,
        "dispatched_to": len(matched),
        "automation_dispatched_to": len(matched_automations),
    }


@webhook_router.post("/microsoft")
async def microsoft_graph_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    validationToken: str | None = None,
    db: Session = Depends(get_db),
):
    """Microsoft Graph change notifications (Teams v1)."""
    settings = get_settings()
    if validationToken:
        from fastapi.responses import PlainTextResponse  # noqa: PLC0415

        return PlainTextResponse(content=validationToken, status_code=200)

    if not settings.m365_teams_notifications_enabled:
        return {"status": "ignored", "reason": "teams notifications disabled"}

    body = await request.body()
    payload = json.loads(body)
    notifications = payload.get("value", [])
    if not notifications:
        return {"status": "ignored", "reason": "no notifications"}

    dispatched = 0
    for note in notifications:
        client_state = str(note.get("clientState") or "")
        if not client_state.startswith("ctxo:"):
            continue
        try:
            instance_id = int(client_state.split(":", 1)[1])
        except (IndexError, ValueError):
            continue
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        if not inst or inst.connector_id != "teams":
            continue
        resource_data = note.get("resourceData") or {}
        event_payload = {
            "teamId": resource_data.get("teamId"),
            "channelId": resource_data.get("channelId"),
            "messageId": resource_data.get("id"),
        }
        if settings.use_celery:
            try:
                from app.background.tasks.connector_sync import sync_connector_incremental  # noqa: PLC0415

                sync_connector_incremental.delay(instance_id, "teams_message", event_payload)
            except Exception:
                background_tasks.add_task(_run_webhook_sync, instance_id, "teams_message", event_payload)
        else:
            background_tasks.add_task(_run_webhook_sync, instance_id, "teams_message", event_payload)
        dispatched += 1

    return {"status": "accepted", "dispatched_to": dispatched}
