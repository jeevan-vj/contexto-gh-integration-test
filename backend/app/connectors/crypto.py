from __future__ import annotations

import json

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings
from app.logging import get_logger

logger = get_logger(__name__)


def _get_fernet() -> Fernet:
    key = get_settings().connector_encryption_key
    if not key:
        raise RuntimeError(
            "CONNECTOR_ENCRYPTION_KEY is not set. "
            "Generate one with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_auth_data(data: dict) -> str:
    f = _get_fernet()
    return f.encrypt(json.dumps(data).encode()).decode()


def decrypt_auth_data(encrypted: str) -> dict:
    f = _get_fernet()
    try:
        return json.loads(f.decrypt(encrypted.encode()))
    except InvalidToken:
        logger.error("decrypt_auth_data_failed", reason="invalid_token")
        raise ValueError("Failed to decrypt auth data – encryption key may have changed")
