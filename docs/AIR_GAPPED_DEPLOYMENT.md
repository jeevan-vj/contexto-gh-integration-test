# Air-Gapped Deployment Guide (J7)

Run Contexto without cloud LLM or embedding APIs — suitable for on-prem support KBs with **Ollama** (chat + embeddings) or **Jan** (chat only via OpenAI-compatible API).

## Architecture

| Component | Air-gap option |
|-----------|----------------|
| Chat LLM | Ollama, Jan (`generic_openai`), or local vLLM |
| Embeddings | **Must** be separate from Jan chat — use Ollama `nomic-embed-text` or another local embed endpoint |
| Vector DB | Qdrant (docker-compose) |
| App DB | PostgreSQL (docker-compose) |
| Workers | Celery + Redis (optional; set `USE_CELERY=false` for minimal installs) |

Jan’s default OpenAI-compatible server on port **1337** serves **chat completions only**. Do not point `EMBEDDING_PROVIDER=generic_openai` at Jan unless you run a dedicated embedding model there.

## Minimal `.env` (no cloud keys)

```bash
# Chat
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://localhost:11434
OPENAI_CHAT_MODEL=llama3.2

# Embeddings (same host, different model)
EMBEDDING_PROVIDER=ollama
OPENAI_EMBEDDING_MODEL=nomic-embed-text

# Infra
DATABASE_URL=postgresql://contexto:contexto@localhost:5432/contexto
QDRANT_URL=http://localhost:6333
JWT_SECRET_KEY=<generate-local-secret>
CONNECTOR_ENCRYPTION_KEY=<fernet-key>

# RAG (after ingest + optional migrate_hybrid.py)
RAG_PROFILE=staging
USE_CELERY=true
```

## Jan as chat-only client

Point Jan (or any OpenAI-compat client) **inbound** to Contexto:

```bash
# Contexto outbound API for Jan "custom provider"
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
# Create tenant API key (curator/admin): POST /api/tenants/{id}/api-keys
# Revoke: DELETE /api/tenants/{id}/api-keys/{key_id}
```

Jan **outbound** (local model):

```bash
LLM_PROVIDER=generic_openai
GENERIC_OPENAI_BASE_URL=http://localhost:1337/v1
GENERIC_OPENAI_CHAT_MODEL=<jan-model-id>
EMBEDDING_PROVIDER=ollama
OLLAMA_BASE_URL=http://localhost:11434
OPENAI_EMBEDDING_MODEL=nomic-embed-text
```

## MCP in locked-down environments

### Connect another harness

Run the backend virtual environment's Python with arguments `-m app.mcp_server` and the backend directory as its working directory. Use absolute paths. Configure the same database, vector index and embedding model as the target instance. This process calls the graph directly. It does not use `CONTEXTO_BASE_URL`.

Give each external harness one project-scoped `CONTEXTO_API_KEY` through its secret store. Leave `CONTEXTO_API_KEYS_FILE` unset for that process. Set `MCP_REQUIRE_API_KEY=true` explicitly because local development permits unauthenticated reads by default.

- Call `list_projects` with `tenant_id` to check the configured scope.
- Pass `tenant_id`, `project_id` and `query` to `ask_contexto` for a cited answer or `search_knowledge` for passages.
- Use `list_documents` and `get_document_content` to inspect a source by name. Treat any `Error:` result as a failed call.

For a harness without MCP support, use [CLI JSON output](CLI.md#use-contexto-from-an-external-harness).

Decision (2026-12-14): `app.mcp_server` sends application logs to standard error in stdio mode. Startup and shutdown logs on standard output broke JSON parsing in a separate client. `tests/test_mcp_stdio.py` checks tool discovery, dispatch and shutdown.

### Configure read access

Enable tenant-scoped MCP auth for read tools:

```bash
MCP_REQUIRE_API_KEY=true
```

Optional payload ceiling for Markdown/plain-text ingest (default `500000`):

```bash
MCP_MAX_TEXT_CHARS=500000
```

One tenant uses `CONTEXTO_API_KEY` in the MCP server environment. Do not commit the key.

Several tenants on one machine use a mode `0600` file, default `~/.contexto/mcp.keys`:

```text
13=ctxo_<harbour-bank-key>
14=ctxo_<metro-health-key>
```

`ingest_text` and, when `MCP_REQUIRE_API_KEY=true`, the read tools pick the line for the requested `tenant_id`. A project-scoped key stays bound to that project. `CONTEXTO_API_KEY` is the fallback when the file has no line for that tenant.

Create the file with one tenant-wide curator key per tenant:

```bash
backend/.venv/bin/python3 backend/scripts/bootstrap_cursor_mcp_keys.py
```

The script reads `DATABASE_URL` from `~/.contexto/prod/.env` before it opens the database. It writes `~/.contexto/mcp.keys` and does not print the secrets.

Local Cursor starts MCP through `backend/scripts/run_contexto_mcp.sh`. That script points `DATABASE_URL` and `QDRANT_URL` at the daily instance, then sets `CONTEXTO_API_KEYS_FILE`. `.cursor/mcp.json` calls the script and does not contain passwords or keys.

```json
{
  "mcpServers": {
    "contexto": {
      "command": "backend/scripts/run_contexto_mcp.sh",
      "args": [],
      "cwd": "./backend"
    }
  }
}
```

Reload the Contexto MCP server in Cursor after changing the script or the key file. A server process that is already running keeps its old environment.

Decision (2026-11-12): `.cursor/mcp.json` stays free of secrets because it is tracked. The checkout `backend/.env` password does not authenticate to the daily Postgres on port 5432, so the launcher exports `DATABASE_URL` and `QDRANT_URL` from `~/.contexto/prod/.env`. Each API key remains tenant-scoped. The key file maps `tenant_id` to a key instead of widening one key across tenants.

### MCP ingest from Cursor (MCP-INGEST-1)

Contexto MCP is **stdio-local** and accepts **Markdown/plain text only** for writes. It does **not** read client filesystem paths, download URLs, or accept binary/base64 uploads.

**Workflow:**

1. Create a tenant API key as a **curator or admin** (`POST /api/tenants/{id}/api-keys`), or run `backend/scripts/bootstrap_cursor_mcp_keys.py` for a local key file.
2. Set `CONTEXTO_API_KEY`, or `CONTEXTO_API_KEYS_FILE`, in the MCP server environment (see above).
3. In Cursor, convert a local PDF/Word/etc. document to Markdown (Cursor-side extraction).
4. Call MCP tool `ingest_text` with `tenant_id`, `project_id`, stable `source_name`, and the Markdown `content`.
5. Verify with `list_documents`, `search_knowledge`, or `ask_contexto`.

**Trust boundary:**

- `ingest_text` always requires a valid API key (even when `MCP_REQUIRE_API_KEY=false` for reads). On a multi-tenant workstation the key comes from `CONTEXTO_API_KEYS_FILE`.
- Key owner must have curator/admin role on the tenant.
- Re-ingesting the same `source_name` for the same tenant/project replaces the prior indexed revision.
- Prefer connectors/REST multipart for large binaries and systems-of-record sync.

## Bootstrap checklist

1. `docker-compose up -d` (Postgres, Qdrant, Redis, workers)
2. `cd backend && uvicorn app.main:app --reload`
3. Register/login, create tenant + project
4. Ingest KB (`data/ecommerce-kb/` sample or connectors disabled)
5. `GET /health/live` — process up. `GET /health/ready` — Postgres, Qdrant, Redis (if `USE_CELERY=true`) must be reachable; chat LLM is optional
6. `GET /api/llm/status` — chat + embedding probes green
7. `GET /api/llm/index-metadata/{tenant_id}` — index model matches embed config
8. Chat smoke test; optional `python scripts/run_golden_eval.py`

## Model change / re-index

See [`EMBEDDING_OPS.md`](./EMBEDDING_OPS.md). Changing `EMBEDDING_PROVIDER` or model requires **full re-ingest** (re-index job E3 is planned).

## Security notes

- No outbound connector sync without explicit OAuth/network policy
- Rotate `JWT_SECRET_KEY` and API keys per environment
- Keep `AUTH_DISABLED=false` outside local dev
- `APP_ENV=production` makes `GET /health/ready` fail closed on placeholder `JWT_SECRET_KEY` or `AUTH_DISABLED=true` (STAB-007)
