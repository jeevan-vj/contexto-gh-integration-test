"""Connector management API — catalog, OAuth, CRUD, webhook, and sync endpoints."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
from dataclasses import asdict
from datetime import datetime, UTC

import httpx
import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.config import get_settings
from app.connectors.crypto import encrypt_auth_data
from app.connectors.registry import CONNECTOR_REGISTRY, get_connector_def, list_connectors
from app.connectors.syncers import get_syncer
from app.logging import get_logger
from app.models.db import ConnectorInstance, SessionLocal, SyncLog
from app.models.schemas import (
    ConnectorCatalogOut,
    ConnectorConfigUpdate,
    ConnectorCreateRequest,
    ConnectorInstanceOut,
    SyncLogOut,
    SyncStatusOut,
)
from app.security.tenant import enforce_tenant_access

router = APIRouter(prefix="/api/connectors", tags=["connectors"])
webhook_router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])
logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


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
        )
        for c in connectors
    ]


# ---------------------------------------------------------------------------
# OAuth flow
# ---------------------------------------------------------------------------


@router.get("/oauth/github/authorize")
def github_oauth_authorize(tenant_id: int, project_id: int | None = None):
    settings = get_settings()
    if not settings.github_client_id:
        raise HTTPException(status_code=500, detail="GitHub OAuth is not configured")

    connector_def = get_connector_def("github")
    if not connector_def or not connector_def.oauth_config:
        raise HTTPException(status_code=500, detail="GitHub connector not found")

    state_payload = json.dumps({
        "tenant_id": tenant_id,
        "project_id": project_id,
        "nonce": secrets.token_urlsafe(16),
    })

    scopes = " ".join(connector_def.oauth_config.scopes)
    authorize_url = (
        f"{connector_def.oauth_config.authorize_url}"
        f"?client_id={settings.github_client_id}"
        f"&redirect_uri={settings.github_oauth_redirect_uri}"
        f"&scope={scopes}"
        f"&state={state_payload}"
    )

    return {"authorize_url": authorize_url}


@router.get("/oauth/callback")
async def oauth_callback(code: str, state: str, db: Session = Depends(get_db)):
    settings = get_settings()

    try:
        state_data = json.loads(state)
        tenant_id = state_data["tenant_id"]
        project_id = state_data.get("project_id")
    except (json.JSONDecodeError, KeyError) as exc:
        raise HTTPException(status_code=400, detail="Invalid state parameter") from exc

    connector_def = get_connector_def("github")
    if not connector_def or not connector_def.oauth_config:
        raise HTTPException(status_code=500, detail="GitHub connector not found")

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            connector_def.oauth_config.token_url,
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret,
                "code": code,
                "redirect_uri": settings.github_oauth_redirect_uri,
            },
            headers={"Accept": "application/json"},
        )

    if resp.status_code != 200:
        logger.error("oauth_token_exchange_failed", status=resp.status_code, body=resp.text[:300])
        raise HTTPException(status_code=400, detail="Failed to exchange OAuth code")

    token_data = resp.json()
    access_token = token_data.get("access_token")
    if not access_token:
        raise HTTPException(status_code=400, detail=f"No access token returned: {token_data.get('error', 'unknown')}")

    async with httpx.AsyncClient() as client:
        user_resp = await client.get(
            "https://api.github.com/user",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"},
        )
    gh_user = user_resp.json() if user_resp.status_code == 200 else {}
    display_name = gh_user.get("login", "GitHub User")

    encrypted = encrypt_auth_data({"access_token": access_token, "token_type": token_data.get("token_type", "bearer")})

    instance = ConnectorInstance(
        tenant_id=tenant_id,
        project_id=project_id,
        connector_id="github",
        display_name=display_name,
        status="active",
        auth_data_encrypted=encrypted,
        config_json=json.dumps({"repos": [], "source_types": ["repository", "issues", "pull_requests", "wiki", "discussions", "readme"]}),
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)

    logger.info("connector_created", connector_id="github", instance_id=instance.id, tenant_id=tenant_id)

    from fastapi.responses import RedirectResponse

    return RedirectResponse(
        url=f"{settings.frontend_base_url}/dashboard/connectors?connected=github&instance_id={instance.id}",
        status_code=302,
    )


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


@router.get("/instances", response_model=list[ConnectorInstanceOut])
def list_instances(
    tenant_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConnectorInstanceOut]:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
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
    enforce_tenant_access(inst.tenant_id, current_user["tenant_ids"])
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
    enforce_tenant_access(inst.tenant_id, current_user["tenant_ids"])

    cfg = inst.config
    if payload.repos is not None:
        cfg["repos"] = payload.repos
    if payload.source_types is not None:
        cfg["source_types"] = payload.source_types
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
    enforce_tenant_access(inst.tenant_id, current_user["tenant_ids"])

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
            import time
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
    enforce_tenant_access(inst.tenant_id, current_user["tenant_ids"])

    if inst.status not in ("active", "error"):
        raise HTTPException(status_code=400, detail=f"Cannot sync instance in '{inst.status}' state")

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
    enforce_tenant_access(inst.tenant_id, current_user["tenant_ids"])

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
    enforce_tenant_access(inst.tenant_id, current_user["tenant_ids"])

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
# GitHub repos proxy (for setup wizard)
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
    enforce_tenant_access(inst.tenant_id, current_user["tenant_ids"])

    from app.connectors.crypto import decrypt_auth_data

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


# ---------------------------------------------------------------------------
# GitHub webhook receiver
# ---------------------------------------------------------------------------


def _verify_github_signature(payload_body: bytes, signature_header: str | None, secret: str) -> bool:
    if not signature_header:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), payload_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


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

    if settings.github_webhook_secret:
        sig = request.headers.get("X-Hub-Signature-256")
        if not _verify_github_signature(body, sig, settings.github_webhook_secret):
            raise HTTPException(status_code=401, detail="Invalid webhook signature")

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

    for inst in matched:
        background_tasks.add_task(_run_webhook_sync, inst.id, event_type, payload)

    logger.info("webhook_dispatched", event=event_type, repo=repo_name, instances=len(matched))
    return {"status": "accepted", "event": event_type, "dispatched_to": len(matched)}
