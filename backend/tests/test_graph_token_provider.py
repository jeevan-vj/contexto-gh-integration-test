"""CF-5: Graph tokens refresh by expiry under a per-instance lock; Graph calls share a budget."""

import json

import pytest
import respx
from httpx import Response
from sqlalchemy.orm import sessionmaker

from app.connectors.credentials import build_oauth_auth_payload
from app.connectors.crypto import decrypt_auth_data, encrypt_auth_data
from app.connectors.framework.coordination import InMemoryCoordinator
from app.connectors.graph.client import GraphClient
from app.connectors.graph.errors import GraphAuthError
from app.connectors.graph.session import (
    TOKEN_REFRESH_SKEW_SECONDS,
    GraphTokenProvider,
    graph_budget_key,
    refresh_lock_name,
)
from app.connectors.rate_limit import InMemoryBudgetBackend, SourceApiLimiter
from app.models.db import ConnectorInstance

TOKEN_URL = "https://login.microsoftonline.com/tid/oauth2/v2.0/token"
NOW = 1_800_000_000.0


class FakeClock:
    def __init__(self, start: float = NOW) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _instance(db_session, tenant, *, auth: dict, auth_mode: str = "delegated") -> ConnectorInstance:
    config = {"auth_mode": auth_mode, "graph_auth": {"tenant_id": "tid", "client_id": "cid", "client_secret": "sec"}}
    inst = ConnectorInstance(
        tenant_id=tenant.id,
        connector_id="teams" if auth_mode == "delegated" else "sharepoint",
        display_name="M365",
        status="active",
        auth_data_encrypted=encrypt_auth_data(auth),
        config_json=json.dumps(config),
    )
    db_session.add(inst)
    db_session.commit()
    return inst


def _provider(db_session, inst, clock, coordinator=None) -> GraphTokenProvider:
    return GraphTokenProvider(
        inst,
        session_factory=sessionmaker(bind=db_session.get_bind(), autoflush=False, autocommit=False),
        coordinator=coordinator or InMemoryCoordinator(clock=clock),
        clock=clock,
        sleep=clock.sleep,
    )


def _stored_auth(db_session, inst) -> dict:
    db_session.expire_all()
    return decrypt_auth_data(db_session.get(ConnectorInstance, inst.id).auth_data_encrypted)


class TestDelegatedTokens:
    @respx.mock
    async def test_fresh_token_is_used_without_refresh(self, db_session, test_tenant):
        route = respx.post(TOKEN_URL)
        inst = _instance(db_session, test_tenant, auth={"access_token": "a1", "refresh_token": "r1", "expires_at": NOW + 3600})
        assert await _provider(db_session, inst, FakeClock())() == "a1"
        assert not route.called

    @respx.mock
    async def test_expired_token_refreshes_and_persists_rotation(self, db_session, test_tenant):
        route = respx.post(TOKEN_URL).mock(
            return_value=Response(200, json={"access_token": "a2", "refresh_token": "r2", "expires_in": 3600})
        )
        inst = _instance(
            db_session,
            test_tenant,
            auth={"access_token": "a1", "refresh_token": "r1", "expires_at": NOW + TOKEN_REFRESH_SKEW_SECONDS - 1},
        )
        assert await _provider(db_session, inst, FakeClock())() == "a2"
        assert route.call_count == 1
        body = route.calls[0].request.content.decode()
        assert "grant_type=refresh_token" in body and "refresh_token=r1" in body
        stored = _stored_auth(db_session, inst)
        assert stored["access_token"] == "a2"
        assert stored["refresh_token"] == "r2"
        assert stored["expires_at"] == NOW + 3600
        raw = db_session.get(ConnectorInstance, inst.id).auth_data_encrypted
        assert "a2" not in raw and "r2" not in raw

    @respx.mock
    async def test_refresh_keeps_old_refresh_token_when_not_rotated(self, db_session, test_tenant):
        respx.post(TOKEN_URL).mock(return_value=Response(200, json={"access_token": "a2", "expires_in": 600}))
        inst = _instance(db_session, test_tenant, auth={"access_token": "a1", "refresh_token": "r1", "expires_at": NOW - 1})
        await _provider(db_session, inst, FakeClock())()
        assert _stored_auth(db_session, inst)["refresh_token"] == "r1"

    @respx.mock
    async def test_unknown_age_token_refreshes(self, db_session, test_tenant):
        route = respx.post(TOKEN_URL).mock(return_value=Response(200, json={"access_token": "a2", "expires_in": 3600}))
        inst = _instance(db_session, test_tenant, auth={"access_token": "a1", "refresh_token": "r1"})
        assert await _provider(db_session, inst, FakeClock())() == "a2"
        assert route.called

    @respx.mock
    async def test_unknown_age_token_without_refresh_token_is_used_as_is(self, db_session, test_tenant):
        route = respx.post(TOKEN_URL)
        inst = _instance(db_session, test_tenant, auth={"access_token": "a1"})
        assert await _provider(db_session, inst, FakeClock())() == "a1"
        assert not route.called

    @respx.mock
    async def test_expired_token_without_refresh_token_fails(self, db_session, test_tenant):
        inst = _instance(db_session, test_tenant, auth={"access_token": "a1", "expires_at": NOW - 10})
        with pytest.raises(GraphAuthError):
            await _provider(db_session, inst, FakeClock())()

    @respx.mock
    async def test_rejected_refresh_raises_auth_error_and_releases_lock(self, db_session, test_tenant):
        respx.post(TOKEN_URL).mock(return_value=Response(400, json={"error": "invalid_grant"}))
        clock = FakeClock()
        coordinator = InMemoryCoordinator(clock=clock)
        inst = _instance(db_session, test_tenant, auth={"access_token": "a1", "refresh_token": "r1", "expires_at": NOW - 1})
        with pytest.raises(GraphAuthError):
            await _provider(db_session, inst, clock, coordinator)()
        assert coordinator.acquire_lock(refresh_lock_name(inst.id), ttl_seconds=60)

    @respx.mock
    async def test_caller_waiting_on_lock_reuses_token_refreshed_by_holder(self, db_session, test_tenant):
        route = respx.post(TOKEN_URL)
        clock = FakeClock()
        coordinator = InMemoryCoordinator(clock=clock)
        inst = _instance(db_session, test_tenant, auth={"access_token": "a1", "refresh_token": "r1", "expires_at": NOW - 1})
        assert coordinator.acquire_lock(refresh_lock_name(inst.id), ttl_seconds=60)
        provider = _provider(db_session, inst, clock, coordinator)

        async def holder_refreshes(seconds: float) -> None:
            await clock.sleep(seconds)
            row = db_session.get(ConnectorInstance, inst.id)
            row.auth_data_encrypted = encrypt_auth_data(
                {"access_token": "a2", "refresh_token": "r2", "expires_at": clock.now + 3600}
            )
            db_session.commit()

        provider._sleep = holder_refreshes
        assert await provider() == "a2"
        assert not route.called

    @respx.mock
    async def test_caller_inside_lock_reuses_token_refreshed_before_it(self, db_session, test_tenant):
        route = respx.post(TOKEN_URL)
        clock = FakeClock()
        inst = _instance(db_session, test_tenant, auth={"access_token": "a1", "refresh_token": "r1", "expires_at": NOW - 1})
        provider = _provider(db_session, inst, clock)
        row = db_session.get(ConnectorInstance, inst.id)
        row.auth_data_encrypted = encrypt_auth_data({"access_token": "a2", "refresh_token": "r2", "expires_at": NOW + 3600})
        db_session.commit()
        assert await provider() == "a2"
        assert not route.called

    @respx.mock
    async def test_lock_wait_times_out(self, db_session, test_tenant):
        clock = FakeClock()
        coordinator = InMemoryCoordinator(clock=lambda: 0.0)
        inst = _instance(db_session, test_tenant, auth={"access_token": "a1", "refresh_token": "r1", "expires_at": NOW - 1})
        assert coordinator.acquire_lock(refresh_lock_name(inst.id), ttl_seconds=60)
        with pytest.raises(GraphAuthError, match="Timed out"):
            await _provider(db_session, inst, clock, coordinator)()

    @respx.mock
    async def test_token_is_cached_in_memory_until_near_expiry(self, db_session, test_tenant):
        route = respx.post(TOKEN_URL).mock(
            side_effect=[
                Response(200, json={"access_token": "a2", "expires_in": 3600}),
                Response(200, json={"access_token": "a3", "expires_in": 3600}),
            ]
        )
        clock = FakeClock()
        inst = _instance(db_session, test_tenant, auth={"access_token": "a1", "refresh_token": "r1", "expires_at": NOW - 1})
        provider = _provider(db_session, inst, clock)
        assert await provider() == "a2"
        clock.now += 3600 - TOKEN_REFRESH_SKEW_SECONDS - 1
        assert await provider() == "a2"
        clock.now += 2
        assert await provider() == "a3"
        assert route.call_count == 2


class TestClientCredentialTokens:
    @respx.mock
    async def test_app_token_is_cached_until_near_expiry(self, db_session, test_tenant):
        route = respx.post(TOKEN_URL).mock(return_value=Response(200, json={"access_token": "app", "expires_in": 3600}))
        clock = FakeClock()
        inst = _instance(db_session, test_tenant, auth={}, auth_mode="client_credentials")
        provider = _provider(db_session, inst, clock)
        assert await provider() == "app"
        assert await provider() == "app"
        assert route.call_count == 1
        body = route.calls[0].request.content.decode()
        assert "grant_type=client_credentials" in body


class TestOAuthPayload:
    def test_records_expiry_and_refresh_token(self):
        payload = build_oauth_auth_payload(
            {"access_token": "a", "refresh_token": "r", "expires_in": 3599, "token_type": "Bearer"}, now=NOW
        )
        assert payload == {"access_token": "a", "token_type": "Bearer", "refresh_token": "r", "expires_at": NOW + 3599}

    def test_omits_expiry_when_provider_sends_none(self):
        payload = build_oauth_auth_payload({"access_token": "a"}, now=NOW)
        assert payload == {"access_token": "a", "token_type": "bearer"}

    def test_ignores_invalid_expiry(self):
        assert "expires_at" not in build_oauth_auth_payload({"access_token": "a", "expires_in": "soon"}, now=NOW)


class TestBudgetKey:
    def test_key_is_graph_app(self, db_session, test_tenant):
        inst = _instance(db_session, test_tenant, auth={}, auth_mode="client_credentials")
        assert graph_budget_key(inst) == "graph:tid:cid"


class RecordingLimiter(SourceApiLimiter):
    def __init__(self) -> None:
        super().__init__(InMemoryBudgetBackend())
        self.acquired: list[tuple[str, int]] = []
        self.paused: list[tuple[str, float]] = []

    async def acquire(self, key: str, *, per_second: int) -> None:
        self.acquired.append((key, per_second))

    async def report_retry_after(self, key: str, seconds: float) -> None:
        self.paused.append((key, seconds))


class TestGraphClientBudget:
    @respx.mock
    async def test_acquires_before_each_request_and_reports_retry_after(self):
        route = respx.get("https://graph.microsoft.com/v1.0/sites")
        route.side_effect = [Response(429, headers={"Retry-After": "4"}), Response(200, json={"value": []})]
        limiter = RecordingLimiter()
        client = GraphClient(token="t", limiter=limiter, budget_key="graph:tid:cid", per_second=8)
        assert await client.get_json("/sites") == {"value": []}
        assert limiter.acquired == [("graph:tid:cid", 8), ("graph:tid:cid", 8)]
        assert limiter.paused == [("graph:tid:cid", 4.0)]

    @respx.mock
    async def test_token_provider_is_asked_before_each_request(self):
        route = respx.get("https://graph.microsoft.com/v1.0/me")
        route.side_effect = [Response(200, json={}), Response(200, json={})]
        tokens = iter(["t1", "t2"])

        async def provider() -> str:
            return next(tokens)

        client = GraphClient(token_provider=provider)
        await client.get_json("/me")
        await client.get_json("/me")
        assert [call.request.headers["Authorization"] for call in route.calls] == ["Bearer t1", "Bearer t2"]

    def test_requires_token_or_provider(self):
        with pytest.raises(ValueError):
            GraphClient()
