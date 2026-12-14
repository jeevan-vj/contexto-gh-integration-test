# Contexto - AI Agent Guidelines

## Project goal

> Contexto is the institutional memory layer for engineering and support teams. It remembers how problems were resolved, understands what changed, and delivers evidence-backed guidance when they happen again.

Confluence stores what people wrote. Jira records what people did. GitHub records what changed. Contexto should connect those records to explain what happened and what to do next.

**Before proposing features or architecture changes:** read [End Goal (North Star) — Do Not Drift](#end-goal-north-star--do-not-drift) and enforce [`.cursor/rules/project-goal-guardrails.mdc`](.cursor/rules/project-goal-guardrails.mdc).

## Agent Rituals (Start Here)

Use these command docs to keep sessions consistent and low-friction:

- `/.cursor/commands/next-slice.md` - choose the next PR-sized item from handoff + backlog docs.
- `/.cursor/commands/spec-tdd.md` - lock scope with acceptance criteria and failing tests first.
- `/.cursor/commands/verify-slice.md` - run focused verification and state what is and is not verified.
- `/.cursor/commands/session-handoff.md` - update `HANDOFF.md` and living docs before stopping.
- `/.cursor/commands/commit-slice.md` - stage and commit only the current slice when asked.
- `/.cursor/commands/adr-new.md` - create the next ADR when architecture changes.
- `/.cursor/commands/stab-pick.md` - claim the next stability item from `docs/STABILITY_HARDENING_BACKLOG.md`.

Primary continuity artifact for fresh sessions: `HANDOFF.md`.

## Problem Statement

Support and engineering teams drown in scattered knowledge — PDFs, specs, KT session notes, email threads, video transcripts, and source code — all siloed across different systems with no unified way to search or query them. This causes slow resolution times, inconsistent answers, knowledge loss, and painful onboarding.

The highest-value problem to solve is repeated production issues across customers/projects where historical resolution context is hard to recover after months.

Contexto uses a multi-tenant knowledge base to support incident recall. The backend:

1. **Ingests heterogeneous sources** (documents, videos, emails, source code) into a vector database for semantic search
2. **Answers natural language questions with cited sources** via a LangGraph RAG pipeline (Gatekeeper → Retrieve → Synthesis)
3. **Enforces multi-tenant isolation** — each organization's data is walled off, with project-level organization
4. **Applies security guardrails** — PII redaction, tenant boundary enforcement, JWT auth, and document access validation

## End Goal (North Star) — Do Not Drift

**End goal:** When an incident recurs, help the engineer recover the previous resolution and assess whether it still applies. Cite the original records for the affected customer and project. Distinguish what the team approved from what it applied and verified. If the evidence leaves a gap, state what remains unknown.

**Value loop (product spine):**
1. **Ingest/sync** from systems of record (docs, tickets, code, chat artifacts)
2. **Remember** resolved issues in tenant/project-scoped indexes
3. **Retrieve** similar historical evidence for a new question/incident
4. **Synthesize** cited, grounded guidance (not unsupported invention)
5. **Expose** that memory via chat UI, OpenAI-compatible API, CLI, and MCP — Contexto is callable memory infrastructure, not only a UI

**What the product is (and is not):**
- Contexto **is** a multi-tenant support memory + incident reasoning layer.
- Contexto **is not** a chatbot product, ticket tracker, wiki, team messenger, or Cursor competitor.
- The **LLM is not the product**. Retrieval quality, tenant/project isolation, stable ingestion identity, and citation-backed grounding are the product. The model is a reasoning engine over that memory.
- **Agentic** here means a **constrained LangGraph orchestration** (`Gatekeeper → Clarify | Retrieve → Synthesis`), not free-form multi-agent autonomy. Prefer deterministic control flow with LLM nodes over unbounded agent swarms.

**Prioritize work that advances the end goal:**
- Recall of prior customer/project issues and resolutions
- Ingestion/sync fidelity from authoritative tools (stable `source_name`, dedup, reconciliation)
- Grounded outputs: triage, root cause, fix plan, incident commander
- Tenant/project isolation, access control, citation quality
- Integration/trigger paths so teams use Contexto from tools they already have

**Out of scope by default** (decline or defer unless an ADR explicitly expands boundary):
- Generic ticket/workflow manager replacing Jira/ADO
- Generic chat platform replacing Slack/Teams
- Docs/wiki authoring replacing Confluence/SharePoint
- Source-code editing competing with Cursor
- Broad PM suite unrelated to incident memory and resolution recall
- Chasing reference-app feature-count parity (Onyx/Jan inform direction; see ADR-0002)

**Anti-drift checks before proposing or shipping a feature:**
1. Does it improve memory, retrieval, grounded incident guidance, isolation, or SoR integration?
2. Does it replace a system of record instead of integrating with it? → stop.
3. Does it treat “more agents / more chat UI / more workflow” as progress without better recall or citations? → stop.
4. Would removing citations/tenant filters still “work”? → that design is wrong.

## Product Boundary (Guardrail)

Contexto should not evolve into a replacement for tools that already do their core jobs well.

- Jira and Azure DevOps remain the ticket/workflow systems of record.
- Confluence and SharePoint remain knowledge authoring systems of record.
- GitHub and Azure Repos remain source code systems of record.
- Slack and Teams remain collaboration systems of record.
- Cursor remains the implementation/coding execution surface.
- Contexto remains the cross-source memory, retrieval, and incident reasoning layer.

Formal ADRs: [`docs/architecture/ADR-0001-contexto-system-boundary.md`](docs/architecture/ADR-0001-contexto-system-boundary.md), [`docs/architecture/ADR-0002-reference-app-deviations.md`](docs/architecture/ADR-0002-reference-app-deviations.md). Cursor agents also enforce [`.cursor/rules/project-goal-guardrails.mdc`](.cursor/rules/project-goal-guardrails.mdc).

The sample use case is an e-commerce support team ("ShopMax") querying 14+ KB articles, KT sessions, and source code via natural language — getting grounded answers with source citations instead of manual document hunting. Demo proof: [`docs/eval/VALUE_PROP_DEMO.md`](docs/eval/VALUE_PROP_DEMO.md).

> Full problem statement: [`docs/PROBLEM_STATEMENT.md`](docs/PROBLEM_STATEMENT.md)

> **Improvement roadmap** (Jan, embeddings, agentic RAG, retrieval): track progress in [`docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`](docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md) 
> **Embedding ops**: [`docs/EMBEDDING_OPS.md`](docs/EMBEDDING_OPS.md) · **RAG tuning / profiles**: [`docs/RAG_TUNING.md`](docs/RAG_TUNING.md)
> **Cerebras KB patterns** (hybrid/RRF/threads/recency — not product parity): [`docs/CEREBRAS_KB_ALIGNMENT.md`](docs/CEREBRAS_KB_ALIGNMENT.md) · article: [How we built our knowledge base](https://www.cerebras.ai/blog/how-we-built-our-knowledge-base)
> **Same-incident conflicts** (current vs older evidence): [`docs/SOURCE_CONFLICTS.md`](docs/SOURCE_CONFLICTS.md)
> **Chat streaming hardening** (lifecycle, stream redaction, cancel, durable turns, resume): [`docs/CHAT_STREAMING_HARDENING_BACKLOG.md`](docs/CHAT_STREAMING_HARDENING_BACKLOG.md)

## Architecture

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│   Frontend      │────▶│   Backend       │────▶│   Vector DB     │
│   (Next.js)     │     │   (FastAPI)     │     │   (Qdrant)      │
│   Port: 3000    │     │   Port: 8000    │     │   Port: 6333    │
└─────────────────┘     └─────────────────┘     └─────────────────┘
                               │
                               ▼
                        ┌─────────────────┐
                        │   LLM Provider  │
                        │ (OpenAI/Ollama) │
                        └─────────────────┘

Optional Neo4j Community (`bolt://localhost:7687`) is a rebuildable incident
context-graph projection. PostgreSQL stays canonical; Qdrant stays the evidence
index. Enable with `RAG_CONTEXT_GRAPH_ENABLED`. The Postgres LLM KG
(`RAG_KG_ENABLED`) is a separate optional path.
```

## Directory Structure

```
Contexto/
├── backend/                 # FastAPI backend
│   ├── app/
│   │   ├── api/            # API routes (auth, chat, ingest, tenants, documents, connectors)
│   │   ├── agents/         # LangGraph agent nodes
│   │   ├── connectors/     # External data source connectors (GitHub, Slack, etc.)
│   │   │   ├── registry.py # Static catalog of available connectors
│   │   │   ├── crypto.py   # Fernet encrypt/decrypt for OAuth tokens
│   │   │   └── syncers/    # Per-provider sync implementations
│   │   │       ├── base.py     # BaseSyncer ABC
│   │   │       └── github.py   # GitHub syncer (code, issues, PRs, wiki, discussions)
│   │   ├── ingestion/      # Document/video/email processing
│   │   ├── context_graph/  # Neo4j incident projection (CG-1)
│   │   ├── models/         # SQLAlchemy models & Pydantic schemas
│   │   ├── security/       # Auth, guardrails, tenant isolation
│   │   └── storage/        # Document storage providers (local, S3, Azure, etc.)
│   ├── tests/              # Pytest test suite
│   ├── uploads/            # Local document storage (when storage_type=local)
│   └── alembic/            # Database migrations
├── frontend/               # Next.js frontend
│   └── src/
│       ├── app/            # App router pages (dashboard, connectors, etc.)
│       ├── components/     # React components
│       │   ├── chat/       # Chat interface components
│       │   ├── connectors/ # Connector marketplace & management UI
│       │   └── layout/     # Sidebar, header, context selector
│       ├── hooks/          # Custom hooks
│       └── lib/            # Utilities
├── data/                   # Sample KB documents
└── docker-compose.yml      # Infrastructure services
```

## Key Technologies

- **Backend**: Python 3.11+, FastAPI, SQLAlchemy, LangChain, LangGraph
- **Frontend**: Next.js 15, React 19, TypeScript, Tailwind CSS, Zustand
- **Database**: PostgreSQL (users/tenants), Qdrant (vector embeddings)
- **LLM**: OpenAI GPT-4 or Ollama (local models)
- **Embeddings**: OpenAI text-embedding-3-small or Ollama nomic-embed-text

## Development Commands

Daily production on this Mac owns **:3000 / :8000** and the `contexto_*_data` volumes. The git checkout uses isolated **:3100 / :8100** and `contexto_dev_*` volumes. See [`docs/LOCAL_PRODUCTION_DEPLOYMENT.md`](docs/LOCAL_PRODUCTION_DEPLOYMENT.md).

### Backend
```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload --port 8100

# One-command local backend bootstrap/start (isolated infra)
cd ..
bash backend/scripts/start_backend_local.sh --with-infra --install
# or auth-disabled quick local mode
bash backend/scripts/start_backend_local.sh --auth-disabled

# Run tests
pytest -v

# Run with coverage
pytest --cov=app --cov-report=html
```

### Frontend
```bash
cd frontend
npm install
npm run dev  # Port 3100; API http://127.0.0.1:8100
```

### Isolated development infrastructure
```bash
./start-dev.sh   # frontend :3100, API :8100, compose project contexto-dev
docker compose -f docker-compose.dev.yml up -d postgres qdrant redis neo4j
```

### Local production on this Mac (daily instance)

Operator guide (layout, promote-when-stable, rollback vs restore): [`docs/LOCAL_PRODUCTION_DEPLOYMENT.md`](docs/LOCAL_PRODUCTION_DEPLOYMENT.md).

```bash
# Day-to-day usage
open http://127.0.0.1:3000

# After a feature is stable on :3100
./scripts/deploy-prod.sh   # working tree → ~/.contexto/prod/current (backs up first)
./scripts/verify-prod.sh   # health + persistence restart check
./scripts/rollback-prod.sh <release-name>   # app only; does not undo Alembic
./scripts/backup-prod.sh
```

Daily instance: `launchd` + `docker-compose.infra-prod.yml`. Data: `contexto_*_data` and `~/.contexto/prod/uploads`. Do not publish a dirty tree that still has unrelated WIP.

### CLI (v0.1)
```bash
cd cli
python -m pip install -e .

# Configure once
contexto config set base_url http://localhost:8000
contexto config set api_key ctxo_<your-key>
contexto config set tenant_id 1

# Ask from terminal
contexto "what changed in checkout incident handling?"
contexto ask -m root_cause "why did retries spike?"
contexto doctor
```

See [`docs/CLI.md`](docs/CLI.md) for full usage.

## API Endpoints

### Authentication
- `POST /api/auth/register` - Register user with a new tenant (409 if the tenant name exists; no joining existing tenants)
- `POST /api/auth/login` - Login, returns JWT
- `GET /api/auth/me` - Get current user

### Tenants & Projects
- `GET /api/tenants` - List user's tenants
- `POST /api/tenants/{id}/projects` - Create project
- `GET /api/tenants/{id}/projects` - List projects

### Ingestion
- `POST /api/ingest/documents` - Upload document (PDF, MD, TXT)
- `POST /api/ingest/videos` - Upload video transcript
- `POST /api/ingest/emails` - Upload email thread
- `GET /api/ingest/status/{job_id}` - Check ingestion status

### Chat
- `POST /api/chat` - Send message, returns SSE stream (`token`, `status`, `citation`, `done`, `error`)
  - **Scoped (default):** `scope_mode: "scoped"` + required `tenant_id` (+ optional `project_id`)
  - **Generic Chat:** `scope_mode: "all_authorized"` (JWT only) — omit `tenant_id`/`project_id`; searches every workspace the user belongs to; attachments rejected; citations include `tenant_id`/`tenant_name`/`project_id`/`project_name`
  - Sessions: `POST /api/sessions` with `scope_mode: "all_authorized"` for persistent generic history; list via `GET /api/sessions?scope_mode=all_authorized`
  - `GET /api/sessions/{id}/messages?limit=&before_id=` — cursor-paginated main-thread history
  - SSE `done` may include `user_message_id`, `assistant_message_id`, timestamps, and `session` summary (persist-before-done)
- `POST /v1/chat/completions` - OpenAI-compatible RAG chat (JWT + `X-Contexto-Tenant-Id` or `ctxo_` API key) — remains single-tenant (generic mode not exposed here)
- `POST /api/tenants/{id}/api-keys` - Create tenant-scoped API key (curator/admin; optional `project_id` must belong to tenant)
- `GET /api/tenants/{id}/api-keys` - List API keys (curator/admin)
- `DELETE /api/tenants/{id}/api-keys/{key_id}` - Revoke API key (curator/admin; rejected by chat auth once inactive)

### Documents
- `GET /api/documents/{tenant_id}/{project_id}/{filename}` - Serve stored document file (requires auth)

### Connectors
- `GET /api/connectors/catalog` - Browse available connectors (with `?category=` and `?search=` filters)
- `GET /api/connectors/oauth/github/authorize` - Start GitHub OAuth flow (returns authorize URL)
- `GET /api/connectors/oauth/callback` - OAuth callback (exchanges code for token, creates instance)
- `GET /api/connectors/instances?tenant_id=X` - List connected instances for a tenant
- `GET /api/connectors/instances/{id}` - Single instance detail
- `PATCH /api/connectors/instances/{id}` - Update config (repos, source types)
- `DELETE /api/connectors/instances/{id}` - Disconnect (revoke token, remove instance)
- `POST /api/connectors/instances/{id}/sync` - Trigger manual full sync
- `GET /api/connectors/instances/{id}/status` - Live sync progress (polled by frontend)
- `GET /api/connectors/instances/{id}/logs` - Sync history
- `GET /api/connectors/instances/{id}/repos` - Proxy to GitHub API for repo listing
- `POST /api/webhooks/github` - GitHub webhook receiver (HMAC-verified, dispatches to syncer)

### Briefings (personal Morning Focus / End-of-Day)
- `GET /api/briefings?tenant_id=` - List owner’s briefing definitions
- `POST /api/briefings` - Create (`morning_focus` | `end_of_day`, project_ids, schedule_time, timezone)
- `GET /api/briefings/{id}` / `PATCH` / `DELETE` - Owner-scoped CRUD
- `POST /api/briefings/{id}/run` - Manual run (idempotent per evidence window)
- `GET /api/briefings/{id}/runs` - Run history with cited `output.final_answer`
- `GET /api/briefings/identities?tenant_id=` / `PUT /api/briefings/identities` - External identity bindings (jira/github/slack)
- Celery Beat `dispatch_due_briefings` every 60s; UI at `/dashboard/briefings`
- Spec: [`docs/SCHEDULED_BRIEFINGS_SPEC.md`](docs/SCHEDULED_BRIEFINGS_SPEC.md)

### Incident memory
- `POST /api/incident-memory/automation-runs/{run_id}/approve` - Persist an approved automation resolution (`resolved_incident`) and enqueue graph projection
- `POST /api/incident-memory/sessions/{id}/draft` - Scoped sessions only; returns editable problem/symptoms/environment/root_causes/fix_steps/verification/issue_key/citations. Does not write Qdrant. 422 for generic chat.
- `POST /api/incident-memory/sessions/{id}/approve` - Persist one `IncidentResolution`, upsert `resolved_incident`, enqueue projection. Idempotent on `session_id`. Sets **In Memory**.
- Citation identity (EKR-006): SSE and persisted citations carry `id` (Qdrant point ID). `agent_trace_json` stores `cited_chunk_ids` and `retrieved_chunk_ids`. Draft `evidence_chunk_ids` holds cited IDs only. Approve returns 422 for evidence IDs the session never retrieved and for citations that match no persisted citation. Citations with a known `id` are replaced by the persisted copy. `POST /api/chat` returns 422 when a scoped session's `tenant_id` (or a set `project_id`) differs from the request, and `POST /api/sessions` returns 422 for a project outside the tenant.
- `PATCH /api/sessions/{id}` `{is_resolved:true}` only marks the session resolved. It no longer auto-indexes `resolved_chat`.

### MCP (stdio; Cursor / external tools)

Entry: `python -m app.mcp_server` (see `.cursor/mcp.json`, [`docs/AIR_GAPPED_DEPLOYMENT.md`](docs/AIR_GAPPED_DEPLOYMENT.md)).

**Read tools:** `search_knowledge`, `ask_contexto`, `list_projects`, `list_documents`, `get_document_content`  
**Write tool (MCP-INGEST-1):** `ingest_text(tenant_id, project_id, source_name, content, source_url="")`. Markdown or plain text only. Requires `CONTEXTO_API_KEY`, or a matching `tenant_id=ctxo_...` line in `CONTEXTO_API_KEYS_FILE` (local default `~/.contexto/mcp.keys`), owned by a curator or admin. Project-scoped keys stay bound to that project. No client paths, URL fetch, or binary upload. Local Cursor starts the server with `backend/scripts/run_contexto_mcp.sh`, which loads the daily `DATABASE_URL` and `QDRANT_URL` from `~/.contexto/prod/.env`. Reload the MCP server after changing that script or the key file.

Shared text path: [`backend/app/ingestion/text.py`](backend/app/ingestion/text.py) + job orchestration [`backend/app/ingestion/text_job.py`](backend/app/ingestion/text_job.py) (also used by connector `_ingest_text`).

## Agent Graph (LangGraph)

Constrained orchestration (not free-form multi-agent). Same memory path; modes (triage / root_cause / fix_plan / incident commander) change the synthesis contract, not the product boundary.

```
START → Gatekeeper → [needs_clarification?]
                          │
              ┌───────────┴───────────┐
              ▼                       ▼
          Clarify                 Retrieve
              │                       │
              ▼                       ▼
             END                  Synthesis
                                      │
                                      ▼
                                     END
```

### Nodes
1. **Gatekeeper**: Validates query, checks if clarification needed
2. **Retrieve**: Tenant/project-scoped vector search in Qdrant for relevant chunks (the memory hit)
3. **Synthesis**: Generates grounded answer with citations + confidence from retrieved context
4. **Clarify**: Returns clarification request to user

**Invariant:** synthesis must remain citation-first and evidence-bound. Do not add unbounded tool-calling agent loops that bypass retrieval grounding or tenant filters.

### Synthesis streaming (important for local/Ollama models)

When SSE streaming is active, synthesis uses a **two-part output format** in the prompt:
1. Plain-text answer (streamed to the user)
2. Delimiter `___CITATIONS_JSON___` + metadata JSON (`citation_ids`, `confidence`)

**Problem:** Many local models (e.g. Ollama `qwen3.5`) ignore the streaming format and return the **non-streaming JSON object** (`{"answer": "...", "confidence": ..., "citation_ids": [...]}`). Previously this raw JSON was streamed token-by-token to the UI.

**Fix (shipped):** [`backend/app/agents/synthesis.py`](backend/app/agents/synthesis.py)
- `_detect_synthesis_stream_format()` — classifies partial output as `pending | text | json | delimited`
- `_invoke_llm_streaming()` — only enqueues answer text; buffers JSON wrapper and emits parsed `answer` at end
- Tests: [`backend/tests/test_synthesis_streaming.py`](backend/tests/test_synthesis_streaming.py)

**Frontend defense:** [`frontend/src/lib/assistant-answer.ts`](frontend/src/lib/assistant-answer.ts) — `normalizeAssistantAnswer()` strips JSON wrappers when loading history, saving messages, and rendering the live stream bubble.

## Chat UI & SSE streaming (Frontend)

Key files:
- [`frontend/src/hooks/use-chat-stream.ts`](frontend/src/hooks/use-chat-stream.ts) — scoped Zustand stream stores, rAF flush scheduler, AbortController stop, perf marks
- [`frontend/src/stores/chat-stream-store.ts`](frontend/src/stores/chat-stream-store.ts) — `main` / `thread` stream state
- [`frontend/src/lib/chat-stream-client.ts`](frontend/src/lib/chat-stream-client.ts) — shared SSE parser (`token`, `status`, `citation`, `done`, `error`)
- [`frontend/src/lib/incremental-markdown.ts`](frontend/src/lib/incremental-markdown.ts) — finalized blocks + live plain-text tail
- [`frontend/src/components/chat/chat-interface.tsx`](frontend/src/components/chat/chat-interface.tsx) — shell + composer; live bubble isolated
- [`frontend/src/components/chat/live-assistant-bubble.tsx`](frontend/src/components/chat/live-assistant-bubble.tsx) — stream-only subscription
- [`frontend/src/components/chat/chat-transcript.tsx`](frontend/src/components/chat/chat-transcript.tsx) — windowed transcript (≤80 mounted rows) + load-older
- [`frontend/src/hooks/use-pinned-scroll.ts`](frontend/src/hooks/use-pinned-scroll.ts) — rAF-coalesced pinned scroll
- [`frontend/performance-budgets.json`](frontend/performance-budgets.json) — CI / lab budgets

**Responsiveness patterns (ChatGPT-class):**
- **Scoped stream stores** — transcript/composer do not subscribe to per-token `answer`
- **Unified rAF flush** — tokens + citations + status + agent steps coalesce ≤1 commit/frame
- **Incremental markdown** — completed blocks memoized; unfinished tail is plain text; `normalizeAssistantAnswer` at done/history only
- **Pinned scroll** — IntersectionObserver / near-bottom; `scrollTop` writes coalesced; no smooth scroll while streaming
- **Cursor pagination** — `GET /api/sessions/{id}/messages`; optimistic append from `done` message IDs (no full-session refresh on send)
- **Windowed transcript** — soft cap 80 mounted rows + `content-visibility`; scroll-up loads older pages
- **Bootstrap cache** — shared tenants/projects/models; tenant/project persisted in `sessionStorage`
- **Perf marks** — `window.__CONTEXTO_CHAT_PERF__.snapshot()` for send → first token → first paint → done

**Lab budgets:** first-token→paint p95 `<50ms`; stream commit p95 `<8ms`; composer interaction `<100ms`; no long task `>50ms`; ≤80 mounted rows; dashboard JS `<200KB` gzip; CLS `<0.05`. Field INP p75 requires production samples.

## Multi-Tenancy

- All data is tenant-isolated via `tenant_id` field
- Users can belong to multiple tenants
- Projects belong to tenants
- Vector chunks are filtered by tenant_id in Qdrant queries

## Environment Variables

```bash
# LLM Configuration
LLM_PROVIDER=openai                   # "openai", "ollama", "anthropic", "azure_openai", "bedrock", "gemini", "groq", "generic_openai"
EMBEDDING_PROVIDER=openai             # Same options minus "groq" (no embeddings)

# OpenAI (LLM_PROVIDER=openai)
OPENAI_API_KEY=sk-xxx
OPENAI_CHAT_MODEL=gpt-4o-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
OLLAMA_BASE_URL=http://localhost:11434

# Anthropic (LLM_PROVIDER=anthropic) — chat only
ANTHROPIC_API_KEY=sk-ant-xxx
ANTHROPIC_CHAT_MODEL=claude-sonnet-4-20250514

# Azure OpenAI (LLM_PROVIDER=azure_openai)
AZURE_OPENAI_API_KEY=xxx
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com/
AZURE_OPENAI_API_VERSION=2024-12-01-preview
AZURE_OPENAI_CHAT_DEPLOYMENT=gpt-4o-mini
AZURE_OPENAI_EMBEDDING_DEPLOYMENT=text-embedding-3-small

# AWS Bedrock (LLM_PROVIDER=bedrock) — uses default AWS credential chain
AWS_BEDROCK_REGION=us-east-1
AWS_BEDROCK_CHAT_MODEL=anthropic.claude-sonnet-4-20250514-v1:0
AWS_BEDROCK_EMBEDDING_MODEL=amazon.titan-embed-text-v2:0
AWS_BEDROCK_PROFILE=                  # Optional named AWS profile

# Google Gemini (LLM_PROVIDER=gemini)
GOOGLE_API_KEY=xxx
GEMINI_CHAT_MODEL=gemini-2.0-flash
GEMINI_EMBEDDING_MODEL=models/text-embedding-004

# Groq (LLM_PROVIDER=groq) — chat only
GROQ_API_KEY=gsk-xxx
GROQ_CHAT_MODEL=llama-3.3-70b-versatile

# Generic OpenAI-compatible (LLM_PROVIDER=generic_openai) — LiteLLM, vLLM, Together, Fireworks, Jan, etc.
GENERIC_OPENAI_BASE_URL=http://localhost:4000/v1
GENERIC_OPENAI_API_KEY=xxx
GENERIC_OPENAI_CHAT_MODEL=my-model
GENERIC_OPENAI_EMBEDDING_MODEL=my-embed

# Jan local chat server (optional inbound LLM — Contexto still owns RAG/KB):
# LLM_PROVIDER=generic_openai
# GENERIC_OPENAI_BASE_URL=http://127.0.0.1:1337/v1

# Outbound OpenAI-compatible Contexto RAG API (for scripts, Cursor, Jan tools):
# POST http://localhost:8000/v1/chat/completions
# Authorization: Bearer <jwt>  +  X-Contexto-Tenant-Id: 1
# or Authorization: Bearer ctxo_<api-key>  (create via POST /api/tenants/{id}/api-keys)

# Database
DATABASE_URL=postgresql://user:pass@localhost:5432/contexto
QDRANT_URL=http://localhost:6333

# Auth
JWT_SECRET_KEY=your-secret-key
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30

# Document Storage
STORAGE_TYPE=local           # "local" (future: "s3", "azure", "sharepoint")
LOCAL_STORAGE_DIR=./uploads  # Directory for local file storage

# GitHub Connector / OAuth
GITHUB_CLIENT_ID=xxx                  # From GitHub OAuth App
GITHUB_CLIENT_SECRET=xxx              # From GitHub OAuth App
GITHUB_WEBHOOK_SECRET=xxx             # Random hex string for webhook HMAC verification
CONNECTOR_ENCRYPTION_KEY=xxx          # Fernet key for encrypting OAuth tokens at rest
GITHUB_OAUTH_REDIRECT_URI=http://localhost:8000/api/connectors/oauth/callback
CONNECTOR_OAUTH_REDIRECT_URI=http://localhost:8000/api/connectors/oauth/callback
FRONTEND_BASE_URL=http://localhost:3000

# Microsoft 365 / Graph (SharePoint app creds + Teams/OneNote OAuth share client id/secret)
# Full operator checklist: docs/M365_INCREMENTAL_SYNC_SPEC.md
SHAREPOINT_TENANT_ID=
SHAREPOINT_CLIENT_ID=
SHAREPOINT_CLIENT_SECRET=
# M365_TEAMS_ENABLED=true
# M365_ONENOTE_ENABLED=true
# M365_TEAMS_NOTIFICATIONS_ENABLED=false

# Incident context graph (rebuildable Neo4j projection; independent of RAG_KG_ENABLED)
# Isolated checkout: start-dev.sh sets NEO4J_URI=bolt://127.0.0.1:7688
# RAG_CONTEXT_GRAPH_ENABLED=false
# NEO4J_URI=bolt://localhost:7687
# NEO4J_USERNAME=neo4j
# NEO4J_PASSWORD=contexto
# NEO4J_DATABASE=neo4j

# Frontend
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

## Testing

### Backend Tests
```bash
cd backend
pytest tests/ -v

# Static contracts (CI runs both; tests/test_static_contracts.py runs them under pytest too)
ruff check app tests   # bans qdrant_client outside app/vectordb, datetime.utcnow, inline imports
lint-imports           # layer contracts in pyproject.toml [tool.importlinter]

# Specific test file
pytest tests/test_api_auth.py -v

# With coverage
pytest --cov=app tests/
```

### E2E Test Script
```bash
cd backend
python scripts/e2e_test.py

# Org scenario (multi-source ShopMax incident → NL Q&A + gap probes)
# See data/shopmax-org-scenario/ and docs/eval/ORG_SCENARIO_GAPS.md
python scripts/e2e_org_scenario.py --out ../docs/eval/org-scenario-last-run.json
python scripts/e2e_org_scenario.py --skip-ingest --fast --tenant-id <id> --project-id <id>

# Enterprise MSP (two customers, three projects, isolation)
# See data/apex-msp-scenario/ and docs/eval/ENTERPRISE_MSP_DEMO.md
python scripts/e2e_enterprise_msp.py --base-url http://127.0.0.1:8000 --fast
python scripts/e2e_enterprise_msp.py --base-url http://127.0.0.1:8100 --fast
```

## Common Tasks

### Adding a New API Endpoint
1. Create route in `backend/app/api/`
2. Add router to `backend/app/main.py`
3. Add Pydantic schemas in `backend/app/models/schemas.py`
4. Write tests in `backend/tests/`

### Adding a New Agent Node
1. Create node function in `backend/app/agents/`
2. Update state in `backend/app/agents/state.py`
3. Add node to graph in `backend/app/agents/graph.py`

### Ingesting New Document Types
1. Add parser in `backend/app/ingestion/`
2. Create API endpoint in `backend/app/api/ingest.py`
3. Update chunking logic in `backend/app/ingestion/common.py`

### Adding a New Storage Provider
1. Create provider class in `backend/app/storage/` implementing `DocumentStorage` base class
2. Implement `save()`, `delete()`, and `get_path()` methods
3. Add provider case in `backend/app/storage/__init__.py` `get_storage_provider()` factory
4. Add any new config settings to `backend/app/config.py`

Example storage provider structure:
```python
from app.storage.base import DocumentStorage

class S3Storage(DocumentStorage):
    def save(self, tenant_id, project_id, filename, file_path) -> str:
        # Upload to S3, return public URL
        pass
    
    def delete(self, tenant_id, project_id, filename) -> bool:
        # Delete from S3
        pass
    
    def get_path(self, tenant_id, project_id, filename) -> Path | None:
        # Return None for remote storage (or download to temp)
        pass
```

### Adding a New Connector (e.g. Slack, Jira)
1. Add a `ConnectorDef` entry in `backend/app/connectors/registry.py` with OAuth config and supported sources
2. Create syncer class in `backend/app/connectors/syncers/` extending `BaseSyncer`
3. Implement `sync()` (full) and `sync_incremental()` (webhook) methods
4. Register syncer in `backend/app/connectors/syncers/__init__.py` `get_syncer()` factory
5. Add new source types to `Citation.source_type` Literal in `backend/app/models/schemas.py`
6. Update evidence labels in `backend/app/agents/synthesis.py`
7. Add OAuth endpoint if different from GitHub pattern in `backend/app/api/connectors.py`

Example syncer structure:
```python
from app.connectors.syncers.base import BaseSyncer, SyncResult

class SlackSyncer(BaseSyncer):
    async def sync(self) -> SyncResult:
        result = SyncResult()
        channels = self.config.get("channels", [])
        for channel in channels:
            self._report_progress(f"Syncing #{channel}...", result.items_synced)
            messages = await self._fetch_messages(channel)
            for msg in messages:
                result.items_synced += self._ingest_text(
                    text=msg["text"],
                    source_name=f"slack/{channel}/{msg['ts']}",
                    source_type="slack_message",
                )
        return result

    async def sync_incremental(self, event_type, payload) -> SyncResult:
        # Handle real-time Slack events
        ...
```

## Document Storage

Original uploaded documents are stored for later viewing via citations in chat responses.

### Storage Providers
- **Local** (`storage_type=local`): Files stored at `./uploads/{tenant_id}/{project_id}/{filename}`
- **S3** (future): AWS S3 or S3-compatible storage
- **Azure** (future): Azure Blob Storage
- **SharePoint** (future): Microsoft SharePoint

### How It Works
1. During ingestion, files are saved via `get_storage_provider().save()`
2. The returned URL is stored in vector DB metadata as `source_url`
3. Chat synthesis includes `source_url` in citations
4. Frontend citation cards link to the document URL
5. Documents are served via `GET /api/documents/{tenant_id}/{project_id}/{filename}` with tenant access validation

## Connectors System

External data sources can be connected via OAuth to automatically sync content into the knowledge base.

Primary extension guide:
- [`docs/CONNECTOR_EXTENSION.md`](docs/CONNECTOR_EXTENSION.md) — includes the 2026-07 architecture decision record (delta sync ledger, PAT/api-key instance creation path, SharePoint app-credential pattern, and implementation pitfalls/fixes).

### Architecture
- **Registry** (`backend/app/connectors/registry.py`): Static catalog of available connectors (GitHub, Slack, Jira, Confluence, Notion, Google Drive)
- **Crypto** (`backend/app/connectors/crypto.py`): Fernet encryption for OAuth tokens stored in DB
- **Syncers** (`backend/app/connectors/syncers/`): Per-provider sync logic extending `BaseSyncer`
- **API** (`backend/app/api/connectors.py`): Catalog, OAuth flow, instance CRUD, sync triggers, webhook receiver
- **Frontend** (`frontend/src/components/connectors/`): Marketplace UI with catalog grid, setup wizard, instance management, live sync progress

### Database Models
- **`ConnectorInstance`**: Tenant's connection to a provider (auth tokens encrypted, config as JSON, sync state)
- **`SyncLog`**: Audit trail per sync run with live `status_message` for progress polling

### GitHub Connector Data Sources
- **Repository code**: `git clone` with OAuth token, reuses `ingest_source_directory()`. Source type: `source_code`
- **Issues + comments**: REST API pagination. Source type: `github_issue`
- **Pull requests + reviews**: REST API. Source type: `github_pr`
- **Wiki**: Clone `.wiki.git` repo. Source type: `github_wiki`
- **Discussions**: GraphQL API. Source type: `github_discussion`
- **README/docs**: Contents API. Source type: `document`

### Sync Modes
- **Full sync**: Triggered manually or on initial connection. Syncs all configured source types
- **Incremental (webhook)**: GitHub webhook events trigger single-item re-ingestion
- **Progress reporting**: `BaseSyncer._report_progress()` writes to `SyncLog.status_message` (throttled to 3s) for live frontend polling via `GET /api/connectors/instances/{id}/status`

### Celery / Redis (Onyx-style)
- **Queue**: Connector sync runs via Celery + Redis when `USE_CELERY=true` (default). Set `USE_CELERY=false` to fall back to FastAPI BackgroundTasks.
- **Tasks**: `sync_connector_instance`, `sync_connector_incremental`, `check_and_sync_connectors`
- **Per-repo**: GitHub enqueues one Celery task per repo for parallelism and finer retries
- **Scheduled**: Celery Beat runs `check_and_sync_connectors` every `SYNC_INTERVAL_HOURS` (default 6h)
- **Delta vs snapshot (EKR-004)**: Jira/Confluence keep one cursor per project/space and delete unseen items only after a complete listing of that scope. A full snapshot runs every `CONNECTOR_FULL_RECONCILE_INTERVAL_HOURS` (default 24h). See `docs/CONNECTOR_EXTENSION.md` Decision 3a.
- **Retries**: Tasks use exponential backoff (max 5 retries, backoff up to 600s)
- **Docker**: `docker-compose up` starts `redis`, `celery-worker`, `celery-beat` alongside backend

### Known Gotchas
- DB datetimes are naive UTC. Use `app.timeutil.utc_now_naive()`; ruff rejects `datetime.utcnow` and naive `strptime`.
- `SQLAlchemy create_all()` does NOT add new columns to existing tables; use `_ensure_*` backfill functions in `init_db()`; use `TIMESTAMP` not SQLite `DATETIME` for Postgres columns
- Sync background threads must use their own `SessionLocal()` and close it in `finally`
- Progress callbacks must throttle DB writes to avoid connection pool exhaustion
- OAuth tokens are Fernet-encrypted at rest; `CONNECTOR_ENCRYPTION_KEY` env var must be set
- For connector diff/polling implementations, keep `source_name` stable (ID-based, not title/name-based) or dedup/delete reconciliation will drift.
- For new connector source types, update backend schema literal + synthesis evidence mapping + frontend citation union in one change.
- **Model picker vs env:** UI may show OpenAI models when `OPENAI_API_KEY` is set even if `LLM_PROVIDER=ollama`. Default selection uses `_configured_model_matches()` in [`backend/app/llm/factory.py`](backend/app/llm/factory.py) (handles `qwen3.5` ↔ `qwen3.5:latest`). Prefer a small local model (e.g. `llama3.2:1b`) for dev responsiveness.
- **`RAG_KG_ENABLED=true`** adds KG entity extraction during retrieval (~60s+ with local Ollama). Default off in `.env.example`; keep off for fast local dev.
- **Ollama large models** (e.g. `qwen3.5` 9.7B) can take 60s+ for synthesis with RAG context; UI stays on "Searching knowledge base…" / "Generating answer" — not a frontend hang.
- **Synthesis JSON leak:** If raw `{"answer":...}` appears in chat, check backend has streaming filter (`test_synthesis_streaming.py`) and frontend `normalizeAssistantAnswer()`.
- **Evidence JSON echo:** Small local models (e.g. `llama3.2`) may append `Evidence:` + the retrieved chunk array into the answer. Backend `_strip_echoed_evidence_suffix` / stream filtering and frontend `normalizeAssistantAnswer` strip that; citations still arrive via SSE `citation` events.

## Security Considerations

- All API endpoints require JWT authentication (except login/register)
- Tenant isolation enforced at API and database level
- Document access validated via `enforce_tenant_access()` before serving files
- PII redaction applied to chat responses
- Guardrails prevent tenant data leakage

## Troubleshooting

### Backend won't start
- Check `.env` file exists with required variables
- Verify Qdrant and PostgreSQL are running
- Check for missing dependencies: `pip install -e ".[dev]"`

### Chat returns empty response
- Verify documents are ingested for the tenant/project
- Check Qdrant has vectors: `curl http://localhost:6333/collections`
- Review backend logs for errors

### Chat appears stuck / very slow
- Check backend logs for `synthesis_started` / `insufficient_quota` (wrong model provider selected)
- Set `RAG_KG_ENABLED=false` unless KG is required
- Use a smaller Ollama model for local dev (`llama3.2:1b`); `qwen3.5` is slow on CPU/Mac
- Confirm `LLM_PROVIDER` matches the model selected in the UI picker

### Chat shows raw JSON instead of formatted answer
- Backend: ensure `_invoke_llm_streaming()` filters JSON wrapper (see Synthesis streaming above)
- Frontend: `normalizeAssistantAnswer()` in `assistant-answer.ts` should strip legacy JSON from history
- Restart backend after synthesis changes

### Frontend can't connect to backend
- Verify CORS settings in backend
- Check `NEXT_PUBLIC_API_BASE_URL` is correct
- Ensure backend is running on port 8000

### Process health vs graph readiness
- `GET /health` and `GET /health/live` are process liveness (`{"status":"ok"}`). They do not probe dependencies.
- `GET /health/ready` is structured (`config`, `postgres`, `qdrant`, `redis`, `chat_provider`, `context_graph`). Postgres, Qdrant, Redis (when `USE_CELERY=true`), insecure production config, and Neo4j (when `RAG_CONTEXT_GRAPH_ENABLED=true`) fail closed with 503. Chat LLM is reported but optional. Chat still fail-softs to vector-only if Neo4j is down.
- Production (`APP_ENV=production`) is not ready if `JWT_SECRET_KEY` is the default placeholder or `AUTH_DISABLED=true`. Details never include secret values or credential URLs.

### Local health panel shows warnings
- Open `GET /api/local/health?tenant_id=<id>&project_id=<id?>` to inspect the raw check payload
- `qdrant` failure: confirm Qdrant is reachable at `QDRANT_URL` and collection exists
- `indexed_chunks` warning: ingest content or run connector sync for the selected tenant/project scope
- `index_embedding_match` warning: re-index after changing embedding provider/model
- `latest_reindex` is **ok** when no re-index job exists — ingest already wrote the index. A missing `ReindexJob` is not “no index”.
- `chat_provider` / `embedding_provider` failure: fix provider credentials/model config in `.env`
- `kg_local_latency` warning: disable `RAG_KG_ENABLED` for faster local loops unless KG is required

### Connectors / sync issues
- If all API requests hang: sync background threads may be exhausting DB connection pool. Restart backend
- If 500 on `/status` endpoint: check for naive vs aware datetime mismatch in time calculations
- If "No workspaces" after adding new DB columns: the column backfill in `init_db()` may not have run. Restart backend
- Generate Fernet key: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- Generate webhook secret: `python -c "import secrets; print(secrets.token_hex(32))"`
- For local webhook testing, use ngrok: `ngrok http 8000`

## Sample Data

E-commerce KB documents are in `data/ecommerce-kb/`:
- Payment Gateway specs and known issues
- Order Management specs and known issues
- Inventory System specs and known issues
- Customer Portal specs and known issues
- KT sessions (Checkout Flow, Incident Response)

Test credentials: `support@shopmax.com` / `shopmax2024`
