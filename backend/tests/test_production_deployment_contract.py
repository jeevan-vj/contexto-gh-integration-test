"""TDD: local production deployment must preserve data and reject dev defaults."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "docker-compose.prod.yml"
REQUIRED_SCRIPTS = (
    "build-prod.sh",
    "backup-prod.sh",
    "deploy-prod.sh",
    "restore-prod.sh",
    "verify-prod.sh",
)


def _compose_text() -> str:
    assert COMPOSE.is_file(), "docker-compose.prod.yml must exist"
    return COMPOSE.read_text()


class TestProductionDeploymentContract:
    def test_production_compose_is_immutable_and_localhost_only(self):
        text = _compose_text()

        assert "./backend:/app" not in text
        assert "./frontend:/app" not in text
        assert "Dockerfile.dev" not in text
        assert "--reload" not in text
        assert "127.0.0.1:3000:3000" in text
        assert "127.0.0.1:8000:8000" in text

    def test_production_compose_reuses_stable_external_data_volumes(self):
        text = _compose_text()

        assert "name: contexto_postgres_data" in text
        assert "name: contexto_qdrant_data" in text
        assert "name: contexto_redis_data" in text
        assert "/data/uploads" in text
        assert "external: true" in text

    def test_production_compose_has_health_and_restart_guards(self):
        text = _compose_text()

        for service in ("postgres:", "qdrant:", "redis:", "backend:", "frontend:"):
            assert service in text
        assert text.count("restart: unless-stopped") >= 7
        assert text.count("healthcheck:") >= 4
        assert ":latest" not in text

    def test_production_compose_does_not_inline_secrets(self):
        text = _compose_text()

        assert ".env.example" not in text
        assert "JWT_SECRET_KEY=change_me" not in text
        assert "POSTGRES_PASSWORD=contexto" not in text
        assert "CONTEXTO_PROD_ENV_FILE" in text

    def test_release_scripts_exist_and_are_shell_safe(self):
        for filename in REQUIRED_SCRIPTS:
            path = ROOT / "scripts" / filename
            assert path.is_file(), f"missing scripts/{filename}"
            text = path.read_text()
            assert "set -euo pipefail" in text
            assert "down -v" not in text
