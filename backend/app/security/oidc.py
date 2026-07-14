"""OIDC authorization code flow helpers (P5)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx
from jose import jwt

from app.config import get_settings


def build_authorize_url(
    *,
    issuer: str,
    client_id: str,
    redirect_uri: str,
    state: str,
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
        }
    )
    return f"{base}/oauth2/v2.0/authorize?{params}"


def create_oidc_state() -> str:
    settings = get_settings()
    expire = datetime.now(UTC) + timedelta(minutes=10)
    return jwt.encode(
        {"purpose": "oidc", "exp": expire},
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )


def verify_oidc_state(state: str) -> bool:
    settings = get_settings()
    try:
        payload = jwt.decode(state, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
        return payload.get("purpose") == "oidc"
    except Exception:
        return False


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


def parse_id_token_email(id_token: str) -> str:
    claims = jwt.get_unverified_claims(id_token)
    email = claims.get("email") or claims.get("preferred_username")
    if not email:
        raise ValueError("OIDC token missing email claim")
    return str(email).lower()
