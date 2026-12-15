# API reference

Route index for the backend. The OpenAPI schema at `http://127.0.0.1:8100/docs` (isolated development) is authoritative for request and response shapes. This page records behavior the schema cannot express.

Moved from `AGENTS.md` on 2026-12-15.

Datetimes in responses and SSE events are ISO 8601 UTC with an explicit offset (`2026-12-14T23:50:02+00:00`). Before 2026-12-15 they had no offset.

## Auth

- `POST /api/auth/register`: registers a user with a new tenant. Returns 409 if the tenant name exists. Users cannot join an existing tenant through registration.
- `POST /api/auth/login`: returns a JWT.
- `GET /api/auth/me`: current user.

Routes that do not use the JWT: `/health`, `/health/live`, `/health/ready`, `POST /api/webhooks/github` (HMAC), `GET /api/connectors/oauth/callback` (OAuth state), and chat routes called with a `ctxo_` API key. `AUTH_DISABLED=true` bypasses auth for local work and fails readiness in production.

## Tenants, projects and API keys

- `GET /api/tenants`, `POST /api/tenants/{id}/projects`, `GET /api/tenants/{id}/projects`.
- `POST /api/tenants/{id}/api-keys`: curator or admin. Optional `project_id` must belong to the tenant.
- `GET /api/tenants/{id}/api-keys`, `DELETE /api/tenants/{id}/api-keys/{key_id}`: curator or admin. Chat auth rejects a revoked key.

## Ingestion and documents

- `POST /api/ingest/documents` (PDF, MD, TXT), `POST /api/ingest/videos` (transcript), `POST /api/ingest/emails`.
- `GET /api/ingest/status/{job_id}`.
- `GET /api/documents/{tenant_id}/{project_id}/{filename}`: serves a stored original after `enforce_tenant_access()`. The ingest step stores the URL as `source_url` in chunk metadata, and citations link to it.

## Chat

`POST /api/chat` returns an SSE stream with these events: `token`, `status`, `agent_step`, `answer_reset`, `citation`, `done`, `error`.

- `answer_reset {reason, pass}`: discard streamed text before a verify-retry pass.
- `done.answer_revised`: true when the saved answer differs from the streamed text.
- `done` may include `user_message_id`, `assistant_message_id`, timestamps and a `session` summary. The route persists before it emits `done`.

Scope:

- **Scoped (default):** `scope_mode: "scoped"` with required `tenant_id` and optional `project_id`. Returns 422 when a scoped session's `tenant_id` (or set `project_id`) differs from the request.
- **Generic chat:** `scope_mode: "all_authorized"`, JWT only. Omit `tenant_id`/`project_id`. Searches every workspace the user belongs to, rejects attachments, and adds `tenant_id`/`tenant_name`/`project_id`/`project_name` to citations.

Sessions:

- `POST /api/sessions` (`scope_mode: "all_authorized"` for persistent generic history). Returns 422 for a project outside the tenant.
- `GET /api/sessions?scope_mode=all_authorized`.
- `GET /api/sessions/{id}/messages?limit=&before_id=`: cursor-paginated main-thread history.
- `PATCH /api/sessions/{id}` `{is_resolved: true}`: marks the session resolved only. It does not index `resolved_chat`.

OpenAI-compatible:

- `POST /v1/chat/completions`: RAG chat with JWT plus `X-Contexto-Tenant-Id`, or a `ctxo_` key. Single-tenant only; generic mode is not exposed here.

## Incident memory

- `POST /api/incident-memory/automation-runs/{run_id}/approve`: persists an approved automation resolution (`resolved_incident`) and enqueues graph projection.
- `POST /api/incident-memory/sessions/{id}/draft`: scoped sessions only (422 for generic chat). Returns editable problem, symptoms, environment, root_causes, fix_steps, verification, issue_key and citations. Does not write Qdrant.
- `POST /api/incident-memory/sessions/{id}/approve`: persists one `IncidentResolution`, upserts `resolved_incident`, enqueues projection. Idempotent on `session_id`. Sets **In Memory**.

Citation identity (EKR-006):

- SSE and persisted citations carry `id` (the Qdrant point ID). `agent_trace_json` stores `cited_chunk_ids` and `retrieved_chunk_ids`.
- Draft `evidence_chunk_ids` holds cited IDs only.
- Approve returns 422 for evidence IDs the session never retrieved and for citations that match no persisted citation. Citations with a known `id` are replaced by the persisted copy.

## Connectors

- `GET /api/connectors/catalog` (`?category=`, `?search=`).
- `GET /api/connectors/oauth/github/authorize`, `GET /api/connectors/oauth/callback`.
- `GET /api/connectors/instances?tenant_id=`, `GET|PATCH|DELETE /api/connectors/instances/{id}`.
- `DELETE /api/connectors/instances/{id}` first removes the Qdrant points the instance indexed (matched on `metadata.connector_instance_id` in its tenant, and its project when set), then the row and its attempts. If Qdrant fails it returns 503 and keeps the instance, so retry the delete.
- `POST /api/connectors/instances/{id}/sync`: manual full sync.
- `GET /api/connectors/instances/{id}/status`: live progress, polled by the frontend.
- `GET /api/connectors/instances/{id}/logs`, `GET /api/connectors/instances/{id}/repos`.
- `POST /api/webhooks/github`: HMAC-verified, dispatches to the syncer.

Sync design, delta versus snapshot and per-provider details: [`CONNECTOR_EXTENSION.md`](CONNECTOR_EXTENSION.md).

## Briefings

Personal Morning Focus and End-of-Day briefings. Spec: [`SCHEDULED_BRIEFINGS_SPEC.md`](SCHEDULED_BRIEFINGS_SPEC.md).

- `GET /api/briefings?tenant_id=`, `POST /api/briefings` (`morning_focus` | `end_of_day`, `project_ids`, `schedule_time`, `timezone`).
- `GET|PATCH|DELETE /api/briefings/{id}`: owner-scoped.
- `POST /api/briefings/{id}/run`: manual run, idempotent per evidence window.
- `GET /api/briefings/{id}/runs`: run history with cited `output.final_answer`.
- `GET /api/briefings/identities?tenant_id=`, `PUT /api/briefings/identities`: external identity bindings (jira, github, slack).
- Celery Beat runs `dispatch_due_briefings` every 60s. UI: `/dashboard/briefings`.

## Health

- `GET /health`, `GET /health/live`: process liveness only.
- `GET /health/ready`: structured readiness. Details in [`LOCAL_PRODUCTION_DEPLOYMENT.md`](LOCAL_PRODUCTION_DEPLOYMENT.md).
- `GET /api/local/health?tenant_id=&project_id=`: tenant-scoped index and provider checks. See [`engineering/issues.md`](engineering/issues.md#troubleshooting-quick-reference).

## MCP (stdio)

Entry: `python -m app.mcp_server`. Read tools: `search_knowledge`, `ask_contexto`, `list_projects`, `list_documents`, `get_document_content`. Write tool: `ingest_text`. Setup, key files and security rules: [`AIR_GAPPED_DEPLOYMENT.md`](AIR_GAPPED_DEPLOYMENT.md).
