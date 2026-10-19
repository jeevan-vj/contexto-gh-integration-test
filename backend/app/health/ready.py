"""Structured readiness probes for `/health/ready`.

Liveness (`/health`, `/health/live`) stays process-only. Readiness fails closed on
Postgres, Qdrant, Redis (when Celery is on), insecure production config, and
Neo4j when `RAG_CONTEXT_GRAPH_ENABLED` is on. Chat LLM is reported but optional.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from redis import Redis
from sqlalchemy import text

from app.config import Settings, get_settings
from app.context_graph.store import Neo4jContextGraphStore
from app.llm.health import probe_chat_health
from app.models.db import SessionLocal
from app.vectordb.client import get_qdrant_client

_CREDENTIAL_URL = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s]+")
_INSECURE_JWT_PLACEHOLDERS = {"", "change_me", "changeme"}
_REDIS_TIMEOUT_SECONDS = 1.0


def probe_postgres() -> None:
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
    finally:
        db.close()


def probe_qdrant() -> None:
    get_qdrant_client().get_collections()


def probe_redis(settings: Settings | None = None) -> None:
    runtime = settings or get_settings()
    client = Redis.from_url(
        runtime.redis_url,
        socket_connect_timeout=_REDIS_TIMEOUT_SECONDS,
        socket_timeout=_REDIS_TIMEOUT_SECONDS,
    )
    try:
        if not client.ping():
            raise RuntimeError("redis ping returned false")
    finally:
        client.close()


def probe_context_graph_ready() -> dict:
    """Probe Neo4j directly. Do not use get_context_graph_store(); it fail-softs to null."""
    store = Neo4jContextGraphStore()
    health_payload = store.health()
    if not health_payload.get("ok") or health_payload.get("backend") != "neo4j":
        raise RuntimeError("context graph health returned not ok")
    return health_payload


def production_config_problems(settings: Settings) -> list[str]:
    if settings.app_env != "production":
        return []
    problems: list[str] = []
    secret = (settings.jwt_secret_key or "").strip()
    if secret.lower() in _INSECURE_JWT_PLACEHOLDERS:
        problems.append("JWT_SECRET_KEY is the default placeholder")
    if settings.auth_disabled:
        problems.append("AUTH_DISABLED is enabled")
    return problems


def safe_details(exc: BaseException) -> str:
    return _CREDENTIAL_URL.sub("[redacted]", str(exc)[:200])


def ready_response() -> tuple[int, dict[str, Any]]:
    settings = get_settings()
    checks: list[dict[str, Any]] = []
    ready = True

    config_problems = production_config_problems(settings)
    if config_problems:
        ready = False
        checks.append(
            _check(
                check_id="config",
                status="fail",
                title="Runtime configuration",
                message="; ".join(config_problems) + ".",
            )
        )
    else:
        checks.append(
            _check(
                check_id="config",
                status="ok",
                title="Runtime configuration",
                message="Runtime config is acceptable for this environment.",
            )
        )

    ready = _append_blocking_probe(
        checks,
        check_id="postgres",
        title="PostgreSQL",
        ok_message="Database connection is healthy.",
        fail_message="Database check failed.",
        probe=probe_postgres,
        ready=ready,
    )
    ready = _append_blocking_probe(
        checks,
        check_id="qdrant",
        title="Qdrant",
        ok_message="Vector database is reachable.",
        fail_message="Qdrant check failed.",
        probe=probe_qdrant,
        ready=ready,
    )

    if settings.use_celery:
        ready = _append_blocking_probe(
            checks,
            check_id="redis",
            title="Redis",
            ok_message="Redis broker is reachable.",
            fail_message="Redis check failed.",
            probe=lambda: probe_redis(settings),
            ready=ready,
        )
    else:
        checks.append(
            _check(
                check_id="redis",
                status="skipped",
                title="Redis",
                message="USE_CELERY is off; Redis broker is not required.",
            )
        )

    checks.append(_chat_provider_check(settings))
    graph_check, graph_ready = _context_graph_check(settings)
    checks.append(graph_check)
    ready = ready and graph_ready

    return 200 if ready else 503, {"status": "ok" if ready else "fail", "checks": checks}


def _append_blocking_probe(
    checks: list[dict[str, Any]],
    *,
    check_id: str,
    title: str,
    ok_message: str,
    fail_message: str,
    probe: Callable[[], None],
    ready: bool,
) -> bool:
    try:
        probe()
        checks.append(_check(check_id=check_id, status="ok", title=title, message=ok_message))
        return ready
    except Exception as exc:
        checks.append(
            _check(
                check_id=check_id,
                status="fail",
                title=title,
                message=fail_message,
                details=safe_details(exc),
            )
        )
        return False


def _chat_provider_check(settings: Settings) -> dict[str, Any]:
    try:
        probe = probe_chat_health(settings)
    except Exception as exc:
        return _check(
            check_id="chat_provider",
            status="fail",
            title="Chat provider",
            message="Chat provider probe failed.",
            details=safe_details(exc),
        )
    provider = probe.get("provider", "unknown")
    model = probe.get("model", "unknown")
    if probe.get("ok"):
        return _check(
            check_id="chat_provider",
            status="ok",
            title="Chat provider",
            message=f"{provider} ({model}) is reachable.",
        )
    return _check(
        check_id="chat_provider",
        status="fail",
        title="Chat provider",
        message=f"{provider} ({model}) is unavailable.",
        details=str(probe.get("error", "unknown_error"))[:200],
    )


def _context_graph_check(settings: Settings) -> tuple[dict[str, Any], bool]:
    if not settings.rag_context_graph_enabled:
        return (
            _check(
                check_id="context_graph",
                status="skipped",
                title="Incident context graph",
                message="RAG_CONTEXT_GRAPH_ENABLED is off; chat uses vector retrieval only.",
            ),
            True,
        )
    try:
        probe_context_graph_ready()
        return (
            _check(
                check_id="context_graph",
                status="ok",
                title="Incident context graph",
                message="Neo4j context graph is reachable.",
            ),
            True,
        )
    except Exception as exc:
        return (
            _check(
                check_id="context_graph",
                status="fail",
                title="Incident context graph",
                message="Context graph is enabled but unreachable.",
                details=safe_details(exc),
            ),
            False,
        )


def _check(
    check_id: str,
    status: str,
    title: str,
    message: str,
    details: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": check_id,
        "status": status,
        "title": title,
        "message": message,
    }
    if details:
        payload["details"] = details
    return payload
