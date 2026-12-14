"""Graph clients bound to a connector instance: expiring tokens and the shared request budget (CF-5).

Access tokens live about an hour, so a long sync asks the provider for a token before every
request. The provider caches the token in memory and only goes to the token endpoint near
expiry. Delegated (OAuth user) tokens refresh under a per-instance lock and the rotated refresh
token is persisted encrypted, so parallel workers do not race each other with the same refresh
token.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.credentials import token_expires_at
from app.connectors.crypto import decrypt_auth_data, encrypt_auth_data
from app.connectors.framework.coordination import Coordinator, get_coordinator
from app.connectors.graph.auth import GraphCredentials, request_graph_token, resolve_graph_credentials
from app.connectors.graph.client import GraphClient
from app.connectors.graph.errors import GraphAuthError
from app.connectors.rate_limit import SourceApiLimiter, get_api_limiter
from app.logging import get_logger
from app.models.db import ConnectorInstance, SessionLocal

logger = get_logger(__name__)

TOKEN_REFRESH_SKEW_SECONDS = 300
REFRESH_LOCK_TTL_SECONDS = 60
REFRESH_LOCK_WAIT_SECONDS = 30.0
REFRESH_LOCK_POLL_SECONDS = 0.5


def refresh_lock_name(instance_id: int) -> str:
    return f"graph_token_refresh:{instance_id}"


def _budget_key(credentials: GraphCredentials) -> str:
    return f"graph:{credentials.tenant_id}:{credentials.client_id}"


def graph_budget_key(instance: ConnectorInstance) -> str:
    """Graph throttles per app per Entra tenant, so every instance on that app shares one budget."""
    return _budget_key(resolve_graph_credentials(instance, auth_data=decrypt_auth_data(instance.auth_data_encrypted)))


class GraphTokenProvider:
    def __init__(
        self,
        instance: ConnectorInstance,
        *,
        session_factory: Callable[[], Session] = SessionLocal,
        coordinator: Coordinator | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.instance_id = instance.id
        self._auth = decrypt_auth_data(instance.auth_data_encrypted)
        self._credentials = resolve_graph_credentials(instance, auth_data=self._auth)
        self._session_factory = session_factory
        self._coordinator = coordinator
        self._clock = clock
        self._sleep = sleep
        self._token: str | None = None
        self._expires_at: float | None = None

    @property
    def credentials(self) -> GraphCredentials:
        return self._credentials

    async def __call__(self) -> str:
        if self._token and self._is_fresh(self._expires_at):
            return self._token
        if self._credentials.auth_mode == "delegated":
            token, expires_at = await self._delegated_token()
        else:
            payload = await request_graph_token(credentials=self._credentials)
            token, expires_at = payload["access_token"], token_expires_at(payload, now=self._clock())
        self._token, self._expires_at = token, expires_at
        return token

    def _is_fresh(self, expires_at: float | None) -> bool:
        return expires_at is not None and expires_at - TOKEN_REFRESH_SKEW_SECONDS > self._clock()

    def _usable(self, auth: dict[str, Any]) -> tuple[str, float | None] | None:
        """The stored token when it can be used without a refresh."""
        token = auth.get("access_token")
        if not token:
            return None
        expires_at = auth.get("expires_at")
        if expires_at is None and not auth.get("refresh_token"):
            # Unknown age and nothing to refresh with: Graph rejects it if it has expired.
            return token, None
        if isinstance(expires_at, int | float) and self._is_fresh(float(expires_at)):
            return token, float(expires_at)
        return None

    async def _delegated_token(self) -> tuple[str, float | None]:
        usable = self._usable(self._auth)
        if usable is not None:
            return usable

        coordinator = self._coordinator or get_coordinator()
        lock = refresh_lock_name(self.instance_id)
        deadline = self._clock() + REFRESH_LOCK_WAIT_SECONDS
        while not coordinator.acquire_lock(lock, ttl_seconds=REFRESH_LOCK_TTL_SECONDS):
            if self._clock() >= deadline:
                raise GraphAuthError("Timed out waiting for another worker to refresh the Graph token")
            await self._sleep(REFRESH_LOCK_POLL_SECONDS)
            usable = self._usable(self._load_auth())
            if usable is not None:
                return usable
        try:
            self._auth = self._load_auth()
            usable = self._usable(self._auth)
            if usable is not None:
                return usable
            payload = await request_graph_token(
                credentials=self._credentials, refresh_token=self._auth.get("refresh_token")
            )
            refreshed = {
                **self._auth,
                "access_token": payload["access_token"],
                "refresh_token": payload.get("refresh_token") or self._auth.get("refresh_token"),
            }
            expires_at = token_expires_at(payload, now=self._clock())
            if expires_at is None:
                refreshed.pop("expires_at", None)
            else:
                refreshed["expires_at"] = expires_at
            self._save_auth(refreshed)
            self._auth = refreshed
            logger.info("graph_delegated_token_refreshed", instance_id=self.instance_id)
            return payload["access_token"], expires_at
        finally:
            coordinator.release_lock(lock)

    def _load_auth(self) -> dict[str, Any]:
        with self._session_factory() as db:
            instance = db.get(ConnectorInstance, self.instance_id)
            if instance is None:
                raise GraphAuthError("Connector instance no longer exists")
            return decrypt_auth_data(instance.auth_data_encrypted)

    def _save_auth(self, auth: dict[str, Any]) -> None:
        with self._session_factory() as db:
            instance = db.get(ConnectorInstance, self.instance_id)
            if instance is None:
                raise GraphAuthError("Connector instance no longer exists")
            instance.auth_data_encrypted = encrypt_auth_data(auth)
            db.commit()


async def acquire_graph_token_for_instance(instance: ConnectorInstance) -> str:
    return await GraphTokenProvider(instance)()


def graph_client_for_instance(
    instance: ConnectorInstance,
    *,
    limiter: SourceApiLimiter | None = None,
) -> GraphClient:
    provider = GraphTokenProvider(instance)
    return GraphClient(
        token_provider=provider,
        limiter=limiter or get_api_limiter(),
        budget_key=_budget_key(provider.credentials),
        per_second=get_settings().connector_graph_requests_per_second,
    )
