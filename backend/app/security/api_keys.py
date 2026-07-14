"""API key generation and verification for OpenAI-compatible access."""

from __future__ import annotations

import hashlib
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.db import ApiKey


API_KEY_PREFIX = "ctxo_"


def generate_api_key() -> tuple[str, str, str]:
    """Return (full_key, key_hash, key_prefix) for storage and one-time display."""
    secret = secrets.token_urlsafe(32)
    full_key = f"{API_KEY_PREFIX}{secret}"
    key_hash = _hash_key(full_key)
    key_prefix = full_key[:12] + "…"
    return full_key, key_hash, key_prefix


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def lookup_api_key(db: Session, bearer_token: str) -> ApiKey | None:
    if not bearer_token.startswith(API_KEY_PREFIX):
        return None
    key_hash = _hash_key(bearer_token)
    return db.scalar(
        select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.is_active.is_(True))
    )
