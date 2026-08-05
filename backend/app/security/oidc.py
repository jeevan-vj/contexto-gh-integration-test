"""OIDC authorization code flow helpers (P5)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from typing import Any

import httpx
from jose import jwt

from app.config import get_settings


def build_authorize_url(
    *,
    issuer: str,
    client_id: str,
    redirect_uri: str,
    state: str,
    nonce: str,
    scopes: str = "openid email profile",
) -> str:
    base = issuer.rstrip("/")
    params = urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "scope": scopes,
            "redirect_uri": redirect_uri,
            "state": state,
            "nonce": nonce,
        }
    )
    return f"{base}/oauth2/v2.0/authorize?{params}"


def create_oidc_state(*, nonce: str) -> str:
    settings = get_settings()
    expire = datetime.now(UTC) + timedelta(minutes=10)
    return jwt.encode(
        {"purpose": "oidc", "nonce": nonce, "exp": expire},
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )


def decode_oidc_state(state: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(state, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except Exception as exc:
        raise ValueError("Invalid OIDC state") from exc
    if payload.get("purpose") != "oidc":
        raise ValueError("Invalid OIDC state purpose")
    nonce = payload.get("nonce")
    if not nonce:
        raise ValueError("Missing OIDC nonce in state")
    return {"nonce": str(nonce)}


def verify_oidc_state(state: str) -> bool:
    try:
        decode_oidc_state(state)
        return True
    except ValueError:
        return False


def create_connector_oauth_state(
    *,
    connector_id: str,
    tenant_id: int,
    user_id: int,
    project_id: int | None,
    expires_at: datetime | None = None,
) -> str:
    settings = get_settings()
    expire = expires_at or (datetime.now(UTC) + timedelta(minutes=10))
    payload = {
        "purpose": "connector_oauth",
        "connector_id": connector_id,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "project_id": project_id,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def verify_connector_oauth_state(state: str) -> dict[str, Any]:
    settings = get_settings()
    payload = jwt.decode(state, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    if payload.get("purpose") != "connector_oauth":
        raise ValueError("Invalid OAuth state purpose")
    connector_id = payload.get("connector_id")
    tenant_id = payload.get("tenant_id")
    user_id = payload.get("user_id")
    if not connector_id or tenant_id is None or user_id is None:
        raise ValueError("OAuth state is missing required claims")
    project_id = payload.get("project_id")
    return {
        "connector_id": str(connector_id),
        "tenant_id": int(tenant_id),
        "user_id": int(user_id),
        "project_id": int(project_id) if project_id is not None else None,
    }


def create_oidc_exchange_code(
    *,
    user_id: int,
    email: str,
    tenant_ids: list[int],
    expires_at: datetime | None = None,
) -> str:
    settings = get_settings()
    expire = expires_at or (datetime.now(UTC) + timedelta(seconds=60))
    payload = {
        "purpose": "oidc_exchange",
        "user_id": user_id,
        "email": email,
        "tenant_ids": tenant_ids,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_oidc_exchange_code(code: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(code, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except Exception as exc:
        raise ValueError("Invalid OIDC exchange code") from exc
    if payload.get("purpose") != "oidc_exchange":
        raise ValueError("Invalid OIDC exchange code purpose")
    email = payload.get("email")
    tenant_ids = payload.get("tenant_ids")
    user_id = payload.get("user_id")
    if not email or not isinstance(tenant_ids, list) or user_id is None:
        raise ValueError("OIDC exchange code missing required claims")
    return {"email": str(email), "user_id": int(user_id), "tenant_ids": [int(tenant_id) for tenant_id in tenant_ids]}


def _jwks_url(issuer: str) -> str:
    return f"{issuer.rstrip('/')}/discovery/v2.0/keys"


def verify_oidc_id_token_claims(*, id_token: str, issuer: str, audience: str, nonce: str) -> dict[str, Any]:
    try:
        header = jwt.get_unverified_header(id_token)
        key_id = header.get("kid")
        algorithm = str(header.get("alg") or "RS256")
        if not key_id:
            raise ValueError("OIDC token missing key id")
        response = httpx.get(_jwks_url(issuer), timeout=15.0)
        response.raise_for_status()
        keys = response.json().get("keys", [])
        signing_key = next((key for key in keys if key.get("kid") == key_id), None)
        if not signing_key:
            raise ValueError("No signing key found for OIDC token")
        claims = jwt.decode(
            id_token,
            signing_key,
            algorithms=[algorithm],
            audience=audience,
            issuer=issuer,
        )
    except Exception as exc:
        raise ValueError(str(exc)) from exc
    if claims.get("nonce") != nonce:
        raise ValueError("OIDC nonce mismatch")
    return claims


def fetch_oidc_token(
    *,
    issuer: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    code: str,
) -> dict:
    base = issuer.rstrip("/")
    token_url = f"{base}/oauth2/v2.0/token"
    data = {
        "grant_type": "authorization_code",
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "redirect_uri": redirect_uri,
    }
    response = httpx.post(token_url, data=data, timeout=15.0)
    response.raise_for_status()
    return response.json()


def parse_id_token_email(*, id_token: str, issuer: str, audience: str, nonce: str) -> str:
    claims = verify_oidc_id_token_claims(id_token=id_token, issuer=issuer, audience=audience, nonce=nonce)
    email = claims.get("email") or claims.get("preferred_username")
    if not email:
        raise ValueError("OIDC token missing email claim")
    return str(email).lower()
