"""Contexto MCP Server – exposes the RAG knowledge base to external coding tools."""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mcp.server.fastmcp import FastMCP

from app.agents.graph import get_graph
from app.config import get_settings
from app.ingestion.text_job import TextIngestValidationError, run_text_ingest_job
from app.llm import get_embeddings
from app.logging import get_logger
from app.mcp.auth import McpAccess, authorize_mcp
from app.models.db import IngestionJob, Project, SessionLocal, Tenant
from app.security.api_keys import lookup_api_key
from app.vectordb.search import search_chunks, search_chunks_by_source

logger = get_logger(__name__)


@dataclass
class AppContext:
    db_factory: type[Session] = field(default_factory=lambda: SessionLocal)


@asynccontextmanager
async def app_lifespan(server: FastMCP) -> AsyncIterator[AppContext]:
    """Initialize shared resources for the MCP server lifetime."""
    logger.info("mcp_server_starting")
    ctx = AppContext(db_factory=SessionLocal)
    try:
        yield ctx
    finally:
        logger.info("mcp_server_stopping")


mcp = FastMCP(
    "Contexto",
    instructions=(
        "Knowledge base for support & engineering context. "
        "Search documents, videos, emails, source code, and resolved chats "
        "ingested into the Contexto RAG system. "
        "Use ingest_text to persist Markdown/plain text into a tenant/project "
        "(requires a curator/admin API key). Do not pass local file paths."
    ),
    lifespan=app_lifespan,
)


def _authorize(
    *,
    tenant_id: int,
    project_id: int | None = None,
    require_ingest: bool = False,
) -> McpAccess | str:
    return authorize_mcp(
        tenant_id=tenant_id,
        project_id=project_id,
        require_ingest=require_ingest,
    )


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def search_knowledge(
    query: str,
    tenant_id: int,
    project_id: int | None = None,
    limit: int | None = None,
) -> str:
    """Semantic search across the Contexto knowledge base.

    Returns the most relevant chunks from ingested documents, videos, emails,
    source code, and resolved support chats. Use this when you need to find
    specific information or context about a topic.

    Args:
        query: Natural-language search query.
        tenant_id: Tenant whose knowledge base to search.
        project_id: Optionally restrict to a single project.
        limit: Max results to return (default uses server config).
    """
    if not query or not query.strip():
        return "Error: query must not be empty."

    access = _authorize(tenant_id=tenant_id, project_id=project_id)
    if isinstance(access, str):
        return access

    settings = get_settings()
    if limit is None:
        limit = settings.rag_top_k

    try:
        embeddings = get_embeddings(settings)
        vector = await asyncio.to_thread(embeddings.embed_query, query.strip())
    except Exception as exc:
        logger.error("mcp_embed_failed", error=str(exc))
        return f"Error: failed to generate embeddings – {exc}"

    try:
        results = await asyncio.to_thread(
            search_chunks,
            query_vector=vector,
            tenant_id=access.tenant_id,
            project_id=access.project_id,
            limit=limit,
        )
    except Exception as exc:
        logger.error("mcp_search_failed", error=str(exc))
        return f"Error: vector search failed – {exc}"

    if not results:
        return "No results found in the knowledge base for your query."

    return _format_search_results(results)


@mcp.tool()
async def ask_contexto(
    query: str,
    tenant_id: int,
    project_id: int | None = None,
) -> str:
    """Ask a question and get a synthesized answer with citations from the knowledge base.

    This runs the full RAG pipeline: retrieval, synthesis, and citation mapping.
    Use this instead of search_knowledge when you want a direct answer rather
    than raw search results.

    Args:
        query: The question to answer.
        tenant_id: Tenant whose knowledge base to query.
        project_id: Optionally restrict to a single project.
    """
    if not query or not query.strip():
        return "Error: query must not be empty."

    access = _authorize(tenant_id=tenant_id, project_id=project_id)
    if isinstance(access, str):
        return access

    try:
        graph = get_graph()
        result = await asyncio.to_thread(
            graph.invoke,
            {
                "message": query.strip(),
                "tenant_id": access.tenant_id,
                "project_id": access.project_id,
                "chat_history": [],
            },
        )
    except Exception as exc:
        logger.error("mcp_ask_failed", error=str(exc))
        return f"Error: RAG pipeline failed – {exc}"

    final = result.get("final_answer", {})
    return _format_rag_answer(final)


@mcp.tool()
async def list_projects(tenant_id: int) -> str:
    """List all knowledge-base projects for a given tenant.

    Args:
        tenant_id: The tenant whose projects to list.
    """
    access = _authorize(tenant_id=tenant_id, project_id=None)
    if isinstance(access, str):
        return access

    def _query():
        db: Session = SessionLocal()
        try:
            stmt = select(Project).where(Project.tenant_id == access.tenant_id)
            if access.project_id is not None:
                stmt = stmt.where(Project.id == access.project_id)
            projects = db.scalars(stmt.order_by(Project.name)).all()

            if not projects:
                return f"No projects found for tenant {access.tenant_id}."

            lines = [f"## Projects for tenant {access.tenant_id}\n"]
            for p in projects:
                lines.append(f"- **{p.name}** (id: {p.id})")
            return "\n".join(lines)
        finally:
            db.close()

    return await asyncio.to_thread(_query)


@mcp.tool()
async def list_documents(
    tenant_id: int,
    project_id: int | None = None,
) -> str:
    """List ingested documents (and their status) for a tenant or project.

    Args:
        tenant_id: Tenant whose documents to list.
        project_id: Optionally restrict to a single project.
    """
    access = _authorize(tenant_id=tenant_id, project_id=project_id)
    if isinstance(access, str):
        return access

    effective_project_id = access.project_id

    def _query():
        db: Session = SessionLocal()
        try:
            stmt = select(IngestionJob).where(IngestionJob.tenant_id == access.tenant_id)
            if effective_project_id is not None:
                stmt = stmt.where(IngestionJob.project_id == effective_project_id)
            stmt = stmt.order_by(IngestionJob.created_at.desc())

            jobs = db.scalars(stmt).all()

            if not jobs:
                scope = (
                    f"project {effective_project_id}"
                    if effective_project_id is not None
                    else f"tenant {access.tenant_id}"
                )
                return f"No documents found for {scope}."

            lines = ["## Ingested Documents\n"]
            for job in jobs:
                lines.append(
                    f"- **{job.source_name}** | type: {job.source_type} | "
                    f"status: {job.status} | project: {job.project_id} | "
                    f"ingested: {job.created_at:%Y-%m-%d %H:%M}"
                )
            return "\n".join(lines)
        finally:
            db.close()

    return await asyncio.to_thread(_query)


@mcp.tool()
async def get_document_content(
    tenant_id: int,
    source_name: str,
    project_id: int | None = None,
) -> str:
    """Retrieve the ingested chunks for a specific document by name.

    Use this when you need the full content of a particular document that
    appeared in search results or the document list.

    Args:
        tenant_id: Tenant that owns the document.
        source_name: Exact name of the source (e.g. "payment-gateway-spec.md").
        project_id: Optionally restrict to a single project.
    """
    if not source_name or not source_name.strip():
        return "Error: source_name must not be empty."

    access = _authorize(tenant_id=tenant_id, project_id=project_id)
    if isinstance(access, str):
        return access

    try:
        results = await asyncio.to_thread(
            search_chunks_by_source,
            tenant_id=access.tenant_id,
            source_name=source_name.strip(),
            project_id=access.project_id,
        )
    except Exception as exc:
        logger.error("mcp_get_document_failed", error=str(exc))
        return f"Error: failed to retrieve document – {exc}"

    if not results:
        return f"No chunks found for document '{source_name}'."

    lines = [f"## Content: {source_name}\n"]
    for i, item in enumerate(results, 1):
        payload = item.get("payload", {})
        text = payload.get("chunk_text", "")
        page = payload.get("page")
        file_path = payload.get("file_path")

        header_parts = [f"### Chunk {i}"]
        if page:
            header_parts.append(f"(page {page})")
        if file_path:
            header_parts.append(f"– `{file_path}`")

        lines.append(" ".join(header_parts))
        lines.append(text)
        lines.append("")
    return "\n".join(lines)


@mcp.tool()
async def ingest_text(
    tenant_id: int,
    project_id: int,
    source_name: str,
    content: str,
    source_url: str = "",
) -> str:
    """Persist Markdown or plain text into the Contexto knowledge base.

    Cursor (or other MCP clients) should convert PDF/Word/etc. to Markdown
    locally, then call this tool with the text. Contexto never reads client
    filesystem paths. Requires CONTEXTO_API_KEY, or a line for this tenant in
    CONTEXTO_API_KEYS_FILE, owned by a curator/admin.

    Re-ingesting the same source_name for the same tenant/project replaces the
    prior indexed revision.

    Args:
        tenant_id: Tenant that will own the knowledge.
        project_id: Project that will own the knowledge.
        source_name: Stable document identity (e.g. "checkout-runbook.md").
        content: Markdown or plain-text body to index.
        source_url: Optional citation URL or URI (not fetched).
    """
    if not source_name or not source_name.strip():
        return "Error: source_name must not be empty."
    if not content or not content.strip():
        return "Error: content must not be empty."

    settings = get_settings()
    max_chars = settings.mcp_max_text_chars
    if len(content) > max_chars:
        return (
            f"Error: content is too large ({len(content)} chars; "
            f"max {max_chars})."
        )

    access = _authorize(
        tenant_id=tenant_id,
        project_id=project_id,
        require_ingest=True,
    )
    if isinstance(access, str):
        return access

    assert access.project_id is not None

    def _run() -> str:
        db: Session = SessionLocal()
        try:
            job, chunk_count = run_text_ingest_job(
                db,
                tenant_id=access.tenant_id,
                project_id=access.project_id,
                source_name=source_name.strip(),
                content=content,
                source_url=(source_url or "").strip(),
                source_type="document",
            )
            return (
                "## Ingest Result\n\n"
                f"- **job_id:** {job.id}\n"
                f"- **status:** {job.status}\n"
                f"- **source_name:** {job.source_name}\n"
                f"- **source_type:** {job.source_type}\n"
                f"- **tenant_id:** {job.tenant_id}\n"
                f"- **project_id:** {job.project_id}\n"
                f"- **chunk_count:** {chunk_count}\n"
            )
        except TextIngestValidationError as exc:
            return f"Error: {exc}"
        except Exception as exc:
            logger.exception("mcp_ingest_text_failed", tenant_id=tenant_id, project_id=project_id)
            return f"Error: text ingest failed – {exc}"
        finally:
            db.close()

    return await asyncio.to_thread(_run)


# ---------------------------------------------------------------------------
# MCP Resources
# ---------------------------------------------------------------------------


@mcp.resource("contexto://tenants")
async def get_tenants() -> str:
    """List tenants and their projects for discovery (scoped when MCP auth is on)."""
    settings = get_settings()
    allowed_tenant_id: int | None = None
    if settings.mcp_require_api_key:
        api_key = os.environ.get("CONTEXTO_API_KEY", "").strip()
        if not api_key:
            return "Error: CONTEXTO_API_KEY environment variable is required for MCP access."
        db = SessionLocal()
        try:
            record = lookup_api_key(db, api_key)
            if record is None:
                return "Error: invalid API key."
            allowed_tenant_id = record.tenant_id
        finally:
            db.close()

    def _query():
        db: Session = SessionLocal()
        try:
            stmt = select(Tenant).order_by(Tenant.name)
            if allowed_tenant_id is not None:
                stmt = stmt.where(Tenant.id == allowed_tenant_id)
            tenants = db.scalars(stmt).all()
            if not tenants:
                return "No tenants found."

            lines = ["## Contexto Tenants\n"]
            for t in tenants:
                lines.append(f"### {t.name} (id: {t.id})")
                if t.projects:
                    for p in t.projects:
                        lines.append(f"  - {p.name} (id: {p.id})")
                else:
                    lines.append("  - _no projects_")
                lines.append("")
            return "\n".join(lines)
        finally:
            db.close()

    return await asyncio.to_thread(_query)


@mcp.resource("contexto://project/{tenant_id}/{project_id}/summary")
async def get_project_summary(tenant_id: int, project_id: int) -> str:
    """Summary of ingested sources for a project, grouped by type."""
    access = _authorize(tenant_id=tenant_id, project_id=project_id)
    if isinstance(access, str):
        return access
    if access.project_id is not None and access.project_id != project_id:
        return "Error: API key is not authorized for this project."

    def _query():
        db: Session = SessionLocal()
        try:
            rows = db.execute(
                select(IngestionJob.source_type, func.count())
                .where(
                    IngestionJob.tenant_id == tenant_id,
                    IngestionJob.project_id == project_id,
                )
                .group_by(IngestionJob.source_type)
            ).all()

            if not rows:
                return f"No ingested sources for project {project_id} in tenant {tenant_id}."

            lines = [f"## Project {project_id} – Source Summary\n"]
            for source_type, count in rows:
                lines.append(f"- **{source_type}**: {count} source(s)")
            return "\n".join(lines)
        finally:
            db.close()

    return await asyncio.to_thread(_query)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _format_search_results(results: list[dict]) -> str:
    """Format vector search results as readable markdown."""
    lines = [f"## Search Results ({len(results)} matches)\n"]
    for i, item in enumerate(results, 1):
        score = item.get("score", 0)
        payload = item.get("payload", {})
        source = payload.get("source_name", "unknown")
        source_type = payload.get("source_type", "document")
        text = payload.get("chunk_text", "")
        page = payload.get("page")
        file_path = payload.get("file_path")
        start_line = payload.get("start_line")
        end_line = payload.get("end_line")

        header = f"### {i}. {source} ({source_type}, score: {score:.2f})"
        lines.append(header)

        if page:
            lines.append(f"Page: {page}")
        if file_path:
            loc = f"File: `{file_path}`"
            if start_line:
                loc += f" (lines {start_line}–{end_line or '?'})"
            lines.append(loc)

        lines.append(f"\n{text}\n")
    return "\n".join(lines)


def _format_rag_answer(final_answer: dict) -> str:
    """Format the RAG pipeline output as readable markdown."""
    answer = final_answer.get("answer", "No answer generated.")
    confidence = final_answer.get("confidence", 0)
    citations = final_answer.get("citations", [])

    lines = [
        "## Answer\n",
        answer,
        f"\n**Confidence:** {confidence:.0%}\n",
    ]

    if citations:
        lines.append("### Citations\n")
        for c in citations:
            name = c.get("source_name", "unknown")
            stype = c.get("source_type", "document")
            snippet = c.get("snippet", "")
            page = c.get("page")
            file_path = c.get("file_path")
            start_line = c.get("start_line")
            end_line = c.get("end_line")

            parts = [f"- **{name}** ({stype})"]
            if page:
                parts.append(f"  page {page}")
            if file_path:
                loc = f"  `{file_path}`"
                if start_line:
                    loc += f" lines {start_line}–{end_line or '?'}"
                parts.append(loc)
            if snippet:
                parts.append(f"  > {snippet[:200]}")
            lines.append("\n".join(parts))

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    transport = sys.argv[1] if len(sys.argv) > 1 else "stdio"
    if transport == "stdio":
        # The client parses every stdout line as JSON-RPC, including during shutdown.
        structlog.configure(logger_factory=structlog.PrintLoggerFactory(file=sys.stderr))
    mcp.run(transport=transport)
