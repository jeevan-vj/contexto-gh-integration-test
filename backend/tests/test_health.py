"""Liveness vs readiness: process, infra, optional LLM, production config."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings


def _check(payload: dict, check_id: str) -> dict:
    return next(item for item in payload["checks"] if item["id"] == check_id)


def _check_ids(payload: dict) -> list[str]:
    return [item["id"] for item in payload["checks"]]


@pytest.fixture
def infra_ok():
    with (
        patch("app.health.ready.probe_postgres"),
        patch("app.health.ready.probe_qdrant"),
        patch("app.health.ready.probe_redis"),
        patch(
            "app.health.ready.probe_chat_health",
            return_value={"ok": True, "provider": "openai", "model": "gpt-4o-mini"},
        ),
    ):
        yield


class TestProcessHealth:
    def test_health_stays_liveness_ok(self, client: TestClient):
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_health_live_is_liveness(self, client: TestClient):
        response = client.get("/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_health_live_ignores_dependency_failures(self, client: TestClient):
        with (
            patch("app.health.ready.probe_postgres", side_effect=RuntimeError("db down")),
            patch("app.health.ready.probe_qdrant", side_effect=RuntimeError("qdrant down")),
        ):
            response = client.get("/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


class TestReadyHealth:
    def test_ready_skips_neo4j_when_graph_disabled(self, client: TestClient, infra_ok):
        disabled = get_settings().model_copy(update={"rag_context_graph_enabled": False})
        with patch("app.health.ready.get_settings", return_value=disabled):
            response = client.get("/health/ready")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        graph = _check(payload, "context_graph")
        assert graph["status"] == "skipped"

    def test_ready_ok_when_graph_enabled_and_neo4j_up(self, client: TestClient, infra_ok):
        enabled = get_settings().model_copy(update={"rag_context_graph_enabled": True})
        health = {"ok": True, "backend": "neo4j", "enabled": True}
        with (
            patch("app.health.ready.get_settings", return_value=enabled),
            patch("app.health.ready.probe_context_graph_ready", return_value=health),
        ):
            response = client.get("/health/ready")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        graph = _check(payload, "context_graph")
        assert graph["status"] == "ok"

    def test_ready_fails_when_graph_enabled_and_neo4j_down(self, client: TestClient, infra_ok):
        enabled = get_settings().model_copy(update={"rag_context_graph_enabled": True})
        with (
            patch("app.health.ready.get_settings", return_value=enabled),
            patch("app.health.ready.probe_context_graph_ready", side_effect=RuntimeError("bolt down")),
        ):
            response = client.get("/health/ready")
        assert response.status_code == 503
        payload = response.json()
        assert payload["status"] == "fail"
        graph = _check(payload, "context_graph")
        assert graph["status"] == "fail"
        assert "bolt" not in str(payload).lower() or "bolt down" in graph.get("details", "")

    def test_ready_reports_postgres_qdrant_redis_when_healthy(self, client: TestClient, infra_ok):
        response = client.get("/health/ready")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        for check_id in ("postgres", "qdrant", "redis", "config", "chat_provider", "context_graph"):
            assert check_id in _check_ids(payload)
        assert _check(payload, "postgres")["status"] == "ok"
        assert _check(payload, "qdrant")["status"] == "ok"
        assert _check(payload, "redis")["status"] == "ok"
        assert _check(payload, "config")["status"] == "ok"

    def test_ready_fails_when_postgres_down(self, client: TestClient):
        with (
            patch("app.health.ready.probe_postgres", side_effect=RuntimeError("connection refused")),
            patch("app.health.ready.probe_qdrant"),
            patch("app.health.ready.probe_redis"),
            patch(
                "app.health.ready.probe_chat_health",
                return_value={"ok": True, "provider": "openai", "model": "gpt-4o-mini"},
            ),
        ):
            response = client.get("/health/ready")
        assert response.status_code == 503
        payload = response.json()
        assert payload["status"] == "fail"
        assert _check(payload, "postgres")["status"] == "fail"
        assert _check(payload, "qdrant")["status"] == "ok"

    def test_ready_fails_when_qdrant_down(self, client: TestClient):
        with (
            patch("app.health.ready.probe_postgres"),
            patch("app.health.ready.probe_qdrant", side_effect=RuntimeError("qdrant timeout")),
            patch("app.health.ready.probe_redis"),
            patch(
                "app.health.ready.probe_chat_health",
                return_value={"ok": True, "provider": "openai", "model": "gpt-4o-mini"},
            ),
        ):
            response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json()["status"] == "fail"
        assert _check(response.json(), "qdrant")["status"] == "fail"

    def test_ready_fails_when_redis_down_and_celery_enabled(self, client: TestClient):
        celery_on = get_settings().model_copy(update={"use_celery": True})
        with (
            patch("app.health.ready.get_settings", return_value=celery_on),
            patch("app.health.ready.probe_postgres"),
            patch("app.health.ready.probe_qdrant"),
            patch("app.health.ready.probe_redis", side_effect=RuntimeError("redis down")),
            patch(
                "app.health.ready.probe_chat_health",
                return_value={"ok": True, "provider": "openai", "model": "gpt-4o-mini"},
            ),
        ):
            response = client.get("/health/ready")
        assert response.status_code == 503
        assert _check(response.json(), "redis")["status"] == "fail"

    def test_ready_skips_redis_when_celery_disabled(self, client: TestClient):
        celery_off = get_settings().model_copy(update={"use_celery": False})
        with (
            patch("app.health.ready.get_settings", return_value=celery_off),
            patch("app.health.ready.probe_postgres"),
            patch("app.health.ready.probe_qdrant"),
            patch(
                "app.health.ready.probe_chat_health",
                return_value={"ok": True, "provider": "openai", "model": "gpt-4o-mini"},
            ),
        ):
            response = client.get("/health/ready")
        assert response.status_code == 200
        redis_check = _check(response.json(), "redis")
        assert redis_check["status"] == "skipped"

    def test_ready_llm_failure_does_not_fail_readiness(self, client: TestClient):
        with (
            patch("app.health.ready.probe_postgres"),
            patch("app.health.ready.probe_qdrant"),
            patch("app.health.ready.probe_redis"),
            patch(
                "app.health.ready.probe_chat_health",
                return_value={"ok": False, "provider": "ollama", "model": "llama3", "error": "ollama_unreachable"},
            ),
        ):
            response = client.get("/health/ready")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        chat = _check(payload, "chat_provider")
        assert chat["status"] == "fail"

    def test_ready_production_rejects_default_jwt_secret(self, client: TestClient, infra_ok):
        insecure = get_settings().model_copy(
            update={"app_env": "production", "jwt_secret_key": "change_me", "auth_disabled": False}
        )
        with patch("app.health.ready.get_settings", return_value=insecure):
            response = client.get("/health/ready")
        assert response.status_code == 503
        payload = response.json()
        config = _check(payload, "config")
        assert config["status"] == "fail"
        assert "JWT_SECRET_KEY" in config["message"]
        assert "change_me" not in str(payload)

    def test_ready_production_rejects_auth_disabled(self, client: TestClient, infra_ok):
        insecure = get_settings().model_copy(
            update={
                "app_env": "production",
                "jwt_secret_key": "a-real-production-secret",
                "auth_disabled": True,
            }
        )
        with patch("app.health.ready.get_settings", return_value=insecure):
            response = client.get("/health/ready")
        assert response.status_code == 503
        config = _check(response.json(), "config")
        assert config["status"] == "fail"
        assert "AUTH_DISABLED" in config["message"]

    def test_ready_local_allows_dev_jwt_placeholder(self, client: TestClient, infra_ok):
        local = get_settings().model_copy(update={"app_env": "local", "jwt_secret_key": "change_me"})
        with patch("app.health.ready.get_settings", return_value=local):
            response = client.get("/health/ready")
        assert response.status_code == 200
        assert _check(response.json(), "config")["status"] == "ok"

    def test_ready_details_do_not_leak_secrets(self, client: TestClient):
        leak = RuntimeError("postgresql://contexto:hunter2@db.internal:5432/contexto timeout")
        with (
            patch("app.health.ready.probe_postgres", side_effect=leak),
            patch("app.health.ready.probe_qdrant"),
            patch("app.health.ready.probe_redis"),
            patch(
                "app.health.ready.probe_chat_health",
                return_value={"ok": True, "provider": "openai", "model": "gpt-4o-mini"},
            ),
        ):
            response = client.get("/health/ready")
        body = response.text
        assert response.status_code == 503
        assert "hunter2" not in body
        assert "postgresql://" not in body
        details = _check(response.json(), "postgres").get("details", "")
        assert details
        assert "hunter2" not in details
