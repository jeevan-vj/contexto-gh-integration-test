"""Microsoft Graph credentials (per-instance + env fallback) and token endpoint calls."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.config import Settings, get_settings
from app.connectors.graph.errors import GraphAuthError, GraphConfigError
from app.models.db import ConnectorInstance


@dataclass(frozen=True)
class GraphCredentials:
    tenant_id: str
    client_id: str
    client_secret: str
    auth_mode: str = "client_credentials"


def resolve_graph_credentials(
    instance: ConnectorInstance,
    settings: Settings | None = None,
    auth_data: dict | None = None,
) -> GraphCredentials:
    settings = settings or get_settings()
    auth = instance.config.get("graph_auth") if isinstance(instance.config, dict) else None
    if not isinstance(auth, dict):
        auth = {}
    auth_data = auth_data or {}

    tenant_id = str(
        auth.get("tenant_id")
        or auth_data.get("tenant_id")
        or instance.config.get("tenant_id")
        or settings.sharepoint_tenant_id
        or ""
    ).strip()
    client_id = str(
        auth.get("client_id")
        or auth_data.get("client_id")
        or settings.sharepoint_client_id
        or ""
    ).strip()
    client_secret = str(
        auth.get("client_secret")
        or auth_data.get("client_secret")
        or settings.sharepoint_client_secret
        or ""
    ).strip()
    auth_mode = str(auth.get("auth_mode") or instance.config.get("auth_mode") or "client_credentials").strip()

    if auth_mode == "delegated":
        return GraphCredentials(
            tenant_id=tenant_id,
            client_id=client_id,
            client_secret=client_secret,
            auth_mode="delegated",
        )

    if not tenant_id or not client_id or not client_secret:
        raise GraphConfigError(
            "Microsoft Graph app credentials are required (tenant_id, client_id, client_secret)"
        )
    return GraphCredentials(
        tenant_id=tenant_id,
        client_id=client_id,
        client_secret=client_secret,
        auth_mode="client_credentials",
    )


async def request_graph_token(
    *,
    credentials: GraphCredentials,
    refresh_token: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Call the token endpoint: client credentials for app auth, refresh_token grant for delegated.

    Returns the provider's token response (`access_token`, optional `refresh_token`, `expires_in`).
    """
    if credentials.auth_mode == "delegated":
        if not refresh_token:
            raise GraphAuthError("Delegated Graph auth requires a refresh token")
        if not credentials.client_id or not credentials.client_secret or not credentials.tenant_id:
            raise GraphConfigError("Delegated refresh requires tenant_id, client_id, and client_secret")
        data = {
            "client_id": credentials.client_id,
            "client_secret": credentials.client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
            "scope": "https://graph.microsoft.com/.default offline_access",
        }
    else:
        data = {
            "client_id": credentials.client_id,
            "client_secret": credentials.client_secret,
            "scope": "https://graph.microsoft.com/.default",
            "grant_type": "client_credentials",
        }

    token_url = f"https://login.microsoftonline.com/{credentials.tenant_id}/oauth2/v2.0/token"
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=30)
    try:
        resp = await http.post(
            token_url,
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        # 400 covers invalid_grant: a revoked or expired refresh token needs a new consent.
        if resp.status_code in (400, 401, 403):
            raise GraphAuthError(f"Graph token request failed: {resp.status_code}", status_code=resp.status_code)
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("access_token"):
            raise GraphAuthError("Graph token response missing access_token")
        return payload
    finally:
        if owns_client:
            await http.aclose()


async def acquire_graph_token(
    *,
    credentials: GraphCredentials,
    refresh_token: str | None = None,
    access_token: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> str:
    if credentials.auth_mode == "delegated" and access_token:
        return access_token
    payload = await request_graph_token(credentials=credentials, refresh_token=refresh_token, client=client)
    return payload["access_token"]
