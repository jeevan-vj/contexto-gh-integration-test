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


def _service_block(compose_text: str, name: str) -> str:
    lines = compose_text.splitlines()
    start = next((i for i, line in enumerate(lines) if line == f"  {name}:"), None)
    assert start is not None, f"missing service {name}"
    end = len(lines)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line.startswith("  ") and not line.startswith("    ") and line.endswith(":"):
            end = index
            break
        if line and not line.startswith((" ", "\t")):
            end = index
            break
    return "\n".join(lines[start:end])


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
        assert "name: contexto_neo4j_data" in text
        assert "/data/uploads" in text
        assert "external: true" in text
        assert "127.0.0.1:7687:7687" in text
        assert "7474:7474" not in text

    def test_production_compose_has_health_and_restart_guards(self):
        text = _compose_text()

        for service in ("postgres:", "qdrant:", "redis:", "neo4j:", "backend:", "frontend:"):
            assert service in text
        assert text.count("restart: unless-stopped") >= 8
        assert text.count("healthcheck:") >= 5
        assert ":latest" not in text
        assert "neo4j:5.26.0-community" in text

    def test_infra_prod_compose_includes_localhost_neo4j(self):
        text = (ROOT / "docker-compose.infra-prod.yml").read_text()
        assert "neo4j:" in text
        assert "127.0.0.1:7687:7687" in text
        assert "name: contexto_neo4j_data" in text
        assert "7474:7474" not in text
        assert "healthcheck:" in text

    def test_prod_neo4j_does_not_ingest_app_env_file(self):
        """Neo4j maps NEO4J_* to conf; the app env file includes NEO4J_DATABASE/URI."""
        for filename in ("docker-compose.infra-prod.yml", "docker-compose.prod.yml"):
            block = _service_block((ROOT / filename).read_text(), "neo4j")
            assert "env_file:" not in block, filename
            assert "NEO4J_AUTH:" in block
            assert "NEO4J_DATABASE" not in block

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

    def test_dev_compose_is_isolated_from_prod_ports_and_volumes(self):
        text = (ROOT / "docker-compose.dev.yml").read_text()

        assert "name: contexto-dev" in text
        assert "name: contexto_dev_postgres_data" in text
        assert "name: contexto_dev_qdrant_data" in text
        assert "name: contexto_dev_redis_data" in text
        assert "name: contexto_dev_neo4j_data" in text
        assert "contexto_postgres_data" not in text
        assert "127.0.0.1:5433:5432" in text
        assert "127.0.0.1:6334:6333" in text
        assert "127.0.0.1:6380:6379" in text
        assert "127.0.0.1:7688:7687" in text
        assert "127.0.0.1:7475:7474" in text
        assert "contexto-local/neo4j:5.26" in text
        assert "wget --no-verbose --tries=1 --spider http://localhost:7474" in text
        assert '"5432:5432"' not in text
        assert '"6333:6333"' not in text
        assert '"6379:6379"' not in text
        assert "127.0.0.1:7687:7687" not in text
        assert "pull_policy: never" in text

    def test_dev_scripts_pin_and_start_isolated_neo4j(self):
        common = (ROOT / "scripts" / "dev-common.sh").read_text()
        start_backend = (ROOT / "backend" / "scripts" / "start_backend_local.sh").read_text()

        assert "contexto-local/neo4j:5.26" in common
        assert "neo4j:5.26.0-community" in common
        assert "public.ecr.aws/docker/library/neo4j:5.26.0-community" in common
        assert "up -d postgres qdrant redis neo4j" in common
        assert "Waiting for Neo4j" in common
        assert 'NEO4J_URI="bolt://127.0.0.1:${DEV_NEO4J_BOLT_PORT}"' in common
        assert "NEO4J_URI=$NEO4J_URI" in start_backend
        assert "postgres/qdrant/redis/neo4j" in start_backend

    def test_deploy_prod_pins_neo4j_without_enabling_the_graph(self):
        deploy = (ROOT / "scripts" / "deploy-prod.sh").read_text()
        prod_common = (ROOT / "scripts" / "prod-common.sh").read_text()

        assert "RAG_CONTEXT_GRAPH_ENABLED=false" in deploy
        assert "NEO4J_AUTH=" in deploy
        assert "NEO4J_URI=bolt://127.0.0.1:7687" in deploy
        assert "contexto-local/neo4j:5.26" in deploy + prod_common
        assert "neo4j:5.26.0-community" in deploy + prod_common
        assert "public.ecr.aws/docker/library/neo4j:5.26.0-community" in deploy + prod_common
        assert "NEO4J_AUTH" in prod_common
        assert "neo4j/contexto" in prod_common

    def test_deploy_prod_leaves_isolated_dev_infra_running(self):
        text = (ROOT / "scripts" / "deploy-prod.sh").read_text()
        assert "docker-compose.dev.yml" not in text
        assert "docker compose -f" not in text or "docker-compose.dev.yml" not in text

    def test_dev_start_scripts_use_offset_app_ports(self):
        start_dev = (ROOT / "start-dev.sh").read_text()
        start_backend = (ROOT / "backend" / "scripts" / "start_backend_local.sh").read_text()
        package_json = (ROOT / "frontend" / "package.json").read_text()

        assert "--port 8100" in start_dev
        assert "-p 3100" in start_dev or "--port 3100" in start_dev
        assert "PORT=\"8100\"" in start_backend
        assert '"dev": "next dev --port 3100"' in package_json

    def test_verify_prod_tracks_installed_alembic_head(self):
        text = (ROOT / "scripts" / "verify-prod.sh").read_text()
        assert "0004_briefing_tables" not in text
        assert "alembic heads" in text
        assert "alembic current" in text

    def test_restore_fails_closed_when_graph_enabled(self):
        text = (ROOT / "scripts" / "restore-prod.sh").read_text()
        assert "rebuild_context_graph.py" in text
        assert "rebuild_context_graph.py || true" not in text
        assert "RAG_CONTEXT_GRAPH_ENABLED" in text

    def test_verify_prod_checks_ready_when_graph_enabled(self):
        text = (ROOT / "scripts" / "verify-prod.sh").read_text()
        assert "/health/ready" in text
        assert "RAG_CONTEXT_GRAPH_ENABLED" in text

    def test_deploy_first_create_leaves_graph_disabled(self):
        deploy = (ROOT / "scripts" / "deploy-prod.sh").read_text()
        assert "RAG_CONTEXT_GRAPH_ENABLED=false" in deploy
        assert "RAG_CONTEXT_GRAPH_ENABLED=true" not in deploy
