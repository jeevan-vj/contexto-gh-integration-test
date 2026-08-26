import time
import uuid

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import (
    api_keys,
    auth,
    automations,
    briefings,
    chat,
    connectors,
    documents,
    incident_memory,
    ingest,
    llm_status,
    local_health,
    openai_compat,
    sessions,
    tenants,
)
from app.config import get_settings
from app.errors import ContextoError, contexto_error_handler
from app.logging import configure_logging, get_logger
from app.models.db import init_db
from app.vectordb.collections import ensure_collection


settings = get_settings()
configure_logging(level=settings.log_level, log_format=settings.log_format)
logger = get_logger(__name__)
app = FastAPI(title="Contexto API", version="0.1.0")
app.add_exception_handler(ContextoError, contexto_error_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.backend_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup() -> None:
    init_db()
    _recover_stale_syncs()
    vector_size = ensure_collection()
    logger.info(
        "startup_complete",
        embedding_provider=settings.embedding_provider,
        vector_dimension=vector_size,
        rag_score_threshold=settings.rag_score_threshold,
        rag_top_k=settings.rag_top_k,
        rag_allow_general_knowledge=settings.rag_allow_general_knowledge,
    )


def _recover_stale_syncs() -> None:
    """Mark any sync logs left 'running' from a previous process as interrupted."""
    from datetime import datetime, UTC
    from sqlalchemy import select, update
    from app.models.db import SessionLocal, SyncLog

    db = SessionLocal()
    try:
        stale = db.scalars(select(SyncLog).where(SyncLog.status == "running")).all()
        if stale:
            db.execute(
                update(SyncLog)
                .where(SyncLog.status == "running")
                .values(
                    status="interrupted",
                    status_message="Server restarted during sync",
                    completed_at=datetime.now(UTC),
                )
            )
            db.commit()
            logger.warning("recovered_stale_syncs", count=len(stale))
    except Exception:
        logger.warning("stale_sync_recovery_failed", exc_info=True)
    finally:
        db.close()


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    request_id = str(uuid.uuid4())
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)

    started_at = time.perf_counter()
    logger.info("request_start", method=request.method, path=str(request.url.path))

    try:
        response = await call_next(request)
    except Exception:
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        logger.exception("request_error", method=request.method, path=str(request.url.path), elapsed_ms=elapsed_ms)
        raise

    elapsed_ms = int((time.perf_counter() - started_at) * 1000)
    logger.info(
        "request_complete",
        method=request.method,
        path=str(request.url.path),
        status_code=response.status_code,
        elapsed_ms=elapsed_ms,
    )
    return response


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/live")
def health_live() -> dict[str, str]:
    return {"status": "ok"}


def probe_context_graph_ready() -> dict:
    """Probe Neo4j directly. Do not use get_context_graph_store(); it fail-softs to null."""
    from app.context_graph.store import Neo4jContextGraphStore

    store = Neo4jContextGraphStore()
    health_payload = store.health()
    if not health_payload.get("ok") or health_payload.get("backend") != "neo4j":
        raise RuntimeError("context graph health returned not ok")
    return health_payload


@app.get("/health/ready")
def health_ready() -> JSONResponse:
    runtime = get_settings()
    checks: list[dict] = []
    ready = True
    if runtime.rag_context_graph_enabled:
        try:
            probe_context_graph_ready()
            checks.append(
                {
                    "id": "context_graph",
                    "status": "ok",
                    "title": "Incident context graph",
                    "message": "Neo4j context graph is reachable.",
                }
            )
        except Exception as exc:
            ready = False
            checks.append(
                {
                    "id": "context_graph",
                    "status": "fail",
                    "title": "Incident context graph",
                    "message": "Context graph is enabled but unreachable.",
                    "details": str(exc)[:200],
                }
            )
    else:
        checks.append(
            {
                "id": "context_graph",
                "status": "skipped",
                "title": "Incident context graph",
                "message": "RAG_CONTEXT_GRAPH_ENABLED is off; chat uses vector retrieval only.",
            }
        )
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ok" if ready else "fail", "checks": checks},
    )


app.include_router(auth.router)
app.include_router(tenants.router)
app.include_router(api_keys.router)
app.include_router(chat.router)
app.include_router(llm_status.router)
app.include_router(local_health.router)
app.include_router(openai_compat.router)
app.include_router(sessions.router)
app.include_router(ingest.router)
app.include_router(documents.router)
app.include_router(connectors.router)
app.include_router(connectors.webhook_router)
app.include_router(automations.router)
app.include_router(briefings.router)
app.include_router(incident_memory.router)
