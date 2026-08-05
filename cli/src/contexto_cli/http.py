from __future__ import annotations

from collections.abc import Mapping

import httpx

from .config import RuntimeSettings


def build_auth_header(settings: RuntimeSettings) -> Mapping[str, str]:
    token = settings.api_key or settings.token
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}


def create_client(*, base_url: str) -> httpx.Client:
    return httpx.Client(base_url=base_url, timeout=30.0)
