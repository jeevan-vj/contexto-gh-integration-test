"""Liveness vs readiness for the incident context graph."""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.config import get_settings


class TestProcessHealth:
    def test_health_stays_liveness_ok(self, client: TestClient):
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_health_live_is_liveness(self, client: TestClient):
        response = client.get("/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


class TestReadyHealth:
    def test_ready_skips_neo4j_when_graph_disabled(self, client: TestClient):
        disabled = get_settings().model_copy(update={"rag_context_graph_enabled": False})
        with patch("app.main.get_settings", return_value=disabled):
            response = client.get("/health/ready")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        graph = next(check for check in payload["checks"] if check["id"] == "context_graph")
        assert graph["status"] == "skipped"

    def test_ready_ok_when_graph_enabled_and_neo4j_up(self, client: TestClient):
        enabled = get_settings().model_copy(update={"rag_context_graph_enabled": True})
        store = MagicMock()
        store.health.return_value = {"ok": True, "backend": "neo4j", "enabled": True}
        with (
            patch("app.main.get_settings", return_value=enabled),
            patch("app.main.probe_context_graph_ready", return_value=store.health.return_value),
        ):
            response = client.get("/health/ready")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        graph = next(check for check in payload["checks"] if check["id"] == "context_graph")
        assert graph["status"] == "ok"

    def test_ready_fails_when_graph_enabled_and_neo4j_down(self, client: TestClient):
        enabled = get_settings().model_copy(update={"rag_context_graph_enabled": True})
        with (
            patch("app.main.get_settings", return_value=enabled),
            patch("app.main.probe_context_graph_ready", side_effect=RuntimeError("bolt down")),
        ):
            response = client.get("/health/ready")
        assert response.status_code == 503
        payload = response.json()
        assert payload["status"] == "fail"
        graph = next(check for check in payload["checks"] if check["id"] == "context_graph")
        assert graph["status"] == "fail"
        assert "bolt" not in str(payload).lower() or "bolt down" in graph.get("details", "")
