"""OAuth token payloads stored (encrypted) on connector instances."""

from __future__ import annotations

import math
from typing import Any


def token_expires_at(token_data: dict[str, Any], *, now: float) -> float | None:
    """Epoch seconds when the access token expires, from the provider's `expires_in`."""
    try:
        expires_in = float(token_data.get("expires_in"))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(expires_in) or expires_in <= 0:
        return None
    return now + expires_in


def build_oauth_auth_payload(token_data: dict[str, Any], *, now: float) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "access_token": token_data["access_token"],
        "token_type": token_data.get("token_type", "bearer"),
    }
    if token_data.get("refresh_token"):
        payload["refresh_token"] = token_data["refresh_token"]
    expires_at = token_expires_at(token_data, now=now)
    if expires_at is not None:
        payload["expires_at"] = expires_at
    return payload
