# Stability Hardening Backlog

Last updated: 2026-10-20

This backlog tracks the robustness and stability work for Contexto. Future agents should pick one item at a time, implement it with tests first, update the item status, and append a progress note before ending the session.

## How To Use This Backlog

1. Pick the highest-priority item with status `todo` or `blocked`.
2. Move it to `in_progress` and add your name/session note in the progress log.
3. Write failing tests for the acceptance criteria before implementation.
4. Implement the smallest change that makes those tests pass.
5. Run focused verification and record the exact commands.
6. Update related living docs with the decision, tradeoff, and constraints.
7. Mark the item `done` only when code, tests, and docs are complete.

## Status Values

- `todo`: Ready to start.
- `in_progress`: Currently being implemented.
- `blocked`: Needs a decision, dependency, or external setup.
- `done`: Implemented, verified, and documented.
- `deferred`: Intentionally postponed with rationale.

## Priority Values

- `P0`: Critical security or production stability risk.
- `P1`: High-impact robustness gap.
- `P2`: Medium-impact hardening or coverage gap.
- `P3`: Cleanup, polish, or operational improvement.

## Workstream Map

```mermaid
flowchart LR
  security[Security Boundaries] --> api[API Stability]
  api --> jobs[Background Jobs]
  jobs --> frontend[Frontend Resilience]
  frontend --> ci[CI And Verification]
  ci --> docs[Living Docs]
```

## Backlog

### STAB-001: Sign And Authenticate Connector OAuth State

- Priority: `P0`
- Status: `done`
- Area: Connectors, auth, tenant isolation
- Target files:
  - `backend/app/api/connectors.py`
  - `backend/app/security/oidc.py`
  - `backend/tests/test_connectors_oauth.py`
- Problem: Connector OAuth state is trusted as plain client-controlled JSON, so a callback can bind a connector token to the wrong tenant.
- Acceptance criteria:
  - OAuth authorize requires an authenticated user.
  - OAuth state is signed, expiring, and includes tenant/user/provider context.
  - Callback rejects unsigned, tampered, expired, or foreign-tenant state.
  - Callback re-checks tenant access before creating a connector instance.
- Test plan:
  - Add negative tests for forged state, expired state, and foreign tenant binding.
  - Add success test for valid signed state.
- Docs to update:
  - `docs/CONNECTOR_EXTENSION.md`

### STAB-002: Fail Closed On GitHub Webhook Verification

- Priority: `P0`
- Status: `done`
- Area: Connectors, webhooks
- Target files:
  - `backend/app/api/connectors.py`
  - `backend/app/config.py`
  - `backend/tests/test_webhooks.py`
- Problem: GitHub webhook signature verification is skipped when `GITHUB_WEBHOOK_SECRET` is unset.
- Acceptance criteria:
  - Missing or invalid signature is rejected when webhook handling is enabled.
  - Missing webhook secret fails closed outside local/dev mode.
  - Valid HMAC signature is accepted.
- Test plan:
  - Add tests for missing signature, invalid signature, valid signature, and missing production secret.
- Docs to update:
  - `docs/CONNECTOR_EXTENSION.md`

### STAB-003: Verify OIDC ID Tokens And Stop Query Token Redirects

- Priority: `P0`
- Status: `done`
- Area: Auth, OIDC
- Target files:
  - `backend/app/security/oidc.py`
  - `backend/app/api/auth.py`
  - `backend/tests/test_oidc.py`
  - `frontend/src/app/login/page.tsx`
- Problem: OIDC ID token claims are read without signature verification, and app JWTs are exposed in redirect query parameters.
- Acceptance criteria:
  - ID token signature, issuer, audience, expiry, and nonce are verified.
  - Forged, expired, wrong-audience, and wrong-issuer tokens are rejected.
  - Redirect flow no longer exposes long-lived JWT in `?token=`.
- Test plan:
  - Extend OIDC tests for token validation and redirect contract.
- Docs to update:
  - `docs/OIDC_SSO.md`

### STAB-004: Enforce API Key RBAC, Revoke, And Project Validation

- Priority: `P1`
- Status: `done`
- Area: API keys, OpenAI-compatible API, tenant isolation
- Target files:
  - `backend/app/api/api_keys.py`
  - `backend/app/security/api_keys.py`
  - `backend/app/api/deps_chat_auth.py`
  - `backend/tests/test_api_keys.py`
  - `backend/tests/test_openai_compat.py`
- Problem: Tenant members can mint API keys, project IDs are not fully validated, and revoke behavior is not exposed.
- Acceptance criteria:
  - API key create/list/revoke requires admin or curator role.
  - `project_id` belongs to the tenant before key creation.
  - Revoked keys are rejected by chat auth.
  - Project-scoped keys cannot widen scope through headers.
- Test plan:
  - Add API key lifecycle tests.
  - Add OpenAI-compatible negative auth matrix.
- Docs to update:
  - `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`

### STAB-005: Apply RBAC Parity To Ingestion And Connector Operations

- Priority: `P1`
- Status: `done`
- Area: RBAC, ingestion, connectors
- Target files:
  - `backend/app/api/ingest.py`
  - `backend/app/api/connectors.py`
  - `backend/tests/test_api_rbac.py`
  - `backend/tests/test_api_connectors.py`
  - `backend/tests/test_api_reindex.py`
- Problem: Some write-heavy paths only check tenant membership while equivalent ingestion paths require curator/admin.
- Acceptance criteria:
  - Git source ingestion requires the same role as document ingestion.
  - KG extraction trigger requires curator/admin.
  - Connector create/update/sync/delete requires curator/admin.
  - Read-only connector status remains member-accessible if product behavior requires it.
- Test plan:
  - Add member-denied and curator/admin-allowed cases for each endpoint.
- Docs to update:
  - `docs/CONNECTOR_EXTENSION.md`

### STAB-006: Block Document Path Traversal And Zip Slip

- Priority: `P1`
- Status: `done`
- Area: Ingestion, document serving, storage
- Target files:
  - `backend/app/api/documents.py`
  - `backend/app/storage/local.py`
  - `backend/app/storage/path_safety.py`
  - `backend/app/api/ingest.py`
  - `backend/tests/test_documents.py`
  - `backend/tests/test_api_ingest.py`
- Problem: File serving and zip extraction need explicit containment checks.
- Acceptance criteria:
  - Document paths are resolved under the tenant/project upload root.
  - Encoded and plain `..` traversal attempts are rejected.
  - Zip entries with absolute paths or parent traversal are rejected.
  - Safe nested paths still work if supported.
- Test plan:
  - Add traversal and zip slip regression tests.
- Docs to update:
  - `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`

### STAB-007: Add Real Liveness And Readiness Checks

- Priority: `P1`
- Status: `done`
- Area: Operations, deploy safety
- Target files:
  - `backend/app/health/ready.py`
  - `backend/app/main.py`
  - `backend/tests/test_health.py`
- Problem: Current health check only confirms the process is alive.
- Acceptance criteria:
  - `/health/live` confirms process liveness without dependency checks.
  - `/health/ready` checks Postgres, Qdrant, Redis/Celery, and optional LLM health.
  - Component results are structured and do not leak secrets.
  - Production rejects insecure config such as `JWT_SECRET_KEY=change_me` or `AUTH_DISABLED=true`.
- Test plan:
  - Add liveness, readiness-success, readiness-failure, and insecure-production-config tests.
- Docs to update:
  - `docs/AIR_GAPPED_DEPLOYMENT.md`

### STAB-008: Prevent Overlapping Connector Syncs And Classify Retries

- Priority: `P1`
- Status: `done`
- Area: Celery, connectors, background jobs
- Target files:
  - `backend/app/api/connectors.py`
  - `backend/app/background/tasks/connector_sync.py`
  - `backend/app/celery_app.py`
  - `backend/tests/test_api_connectors.py`
  - `backend/tests/test_connector_tasks.py`
- Problem: Manual sync, scheduled sync, and webhooks can overlap; permanent and transient failures retry the same way.
- Acceptance criteria:
  - Only one sync can run per connector instance.
  - Duplicate sync requests return current sync status or a clear conflict.
  - FastAPI fallback and Celery path enforce the same sync eligibility.
  - Transient failures retry; permanent auth/config failures do not retry repeatedly.
- Test plan:
  - Add duplicate-sync, fallback-parity, transient-retry, and permanent-failure tests.
- Docs to update:
  - `docs/CONNECTOR_EXTENSION.md`

### STAB-009: Introduce Alembic Migration Discipline

- Priority: `P1`
- Status: `done`
- Area: Database, CI, deploy safety
- Target files:
  - `backend/app/models/db.py`
  - `backend/alembic`
  - `backend/pyproject.toml`
  - `.github/workflows/ci.yml`
- Problem: Runtime schema patching with `create_all()` and `_ensure_*` functions is fragile for production deploys.
- Acceptance criteria:
  - Existing schema changes are represented by Alembic revisions.
  - Fresh Postgres DB can migrate to head.
  - CI runs a migration smoke test.
  - Runtime schema patching is reduced or clearly limited to dev/test bootstrap.
- Test plan:
  - Add CI migration smoke command.
  - Run selected DB-backed tests after migration.
- Docs to update:
  - `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`

### STAB-010: Add Frontend Route Protection And Auth Error Handling

- Priority: `P1`
- Status: `done`
- Area: Frontend auth, API client
- Target files:
  - `frontend/src/lib/auth.ts`
  - `frontend/src/lib/api-client.ts`
  - `frontend/src/app/login/page.tsx`
  - `frontend/src/app/dashboard/layout.tsx`
  - `frontend/middleware.ts`
- Problem: Dashboard routes can be reached without a token, and expired sessions fail opaquely.
- Acceptance criteria:
  - Unauthenticated dashboard access redirects or renders a login-required state.
  - `apiFetch` has typed errors and centralized 401/403 handling.
  - Logout clears local auth state.
  - Login displays backend error details safely.
- Test plan:
  - Add API client tests and auth rendering tests.
  - Add e2e check for protected dashboard behavior if feasible.
- Docs to update:
  - `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`

### STAB-011: Make Chat Streaming And Session Failures Visible

- Priority: `P1`
- Status: `todo`
- Area: Frontend chat, SSE, sessions
- Target files:
  - `frontend/src/hooks/use-chat-stream.ts`
  - `frontend/src/lib/chat-stream-client.ts`
  - `frontend/src/lib/assistant-answer.ts`
  - `frontend/src/components/chat/chat-interface.tsx`
  - `frontend/src/components/chat/thread-panel.tsx`
- Problem: Unknown SSE events can break streams, thread answers can leak JSON wrappers, and upload/session failures can be swallowed.
- Acceptance criteria:
  - Unknown SSE event types are ignored or surfaced without crashing the stream.
  - Thread and main chat both normalize JSON-wrapped assistant answers.
  - Upload failure blocks send or shows visible inline error.
  - Session creation/save failure is visible to the user.
- Test plan:
  - Add tests for SSE parsing, unknown events, answer normalization, upload failure, and abort behavior.
- Docs to update:
  - `docs/RAG_TUNING.md`

### STAB-012: Persist Tenant Context And Bound Connector Polling

- Priority: `P2`
- Status: `todo`
- Area: Frontend tenant UX, connectors
- Target files:
  - `frontend/src/hooks/use-tenant-context.ts`
  - `frontend/src/components/layout/context-selector.tsx`
  - `frontend/src/app/dashboard/connectors/page.tsx`
  - `frontend/src/components/connectors/connector-setup-modal.tsx`
  - `frontend/src/components/connectors/instance-row.tsx`
- Problem: Tenant/project context resets on refresh, fetch failures look like empty state, and connector polling can run indefinitely.
- Acceptance criteria:
  - Selected tenant/project restores after refresh.
  - Context selector shows explicit loading, error, and empty states.
  - Connector polling pauses when the tab is hidden.
  - Long-running sync polling backs off or shows a stuck-sync message.
- Test plan:
  - Add tenant context and connector polling tests.
- Docs to update:
  - `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`

### STAB-013: Expand Backend And Frontend CI Gates

- Priority: `P1`
- Status: `todo`
- Area: CI, verification
- Target files:
  - `.github/workflows/ci.yml`
  - `frontend/package.json`
  - `frontend/vitest.config.ts`
  - `frontend/playwright.config.ts`
  - `backend/tests`
- Problem: CI does not catch enough production-like failures, especially frontend production build, Qdrant-backed paths, migrations, and advanced RAG flags.
- Acceptance criteria:
  - Frontend CI runs tests and production build.
  - Backend CI includes migration smoke test.
  - Backend CI includes Qdrant-backed or mocked integration coverage for retrieval-sensitive paths.
  - At least one deterministic RAG flag matrix is covered.
- Test plan:
  - Validate CI commands locally before workflow update where possible.
- Docs to update:
  - `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`

### STAB-014: Add Redis-Backed Rate Limiting

- Priority: `P2`
- Status: `todo`
- Area: Rate limiting, API stability
- Target files:
  - `backend/app/security/rate_limit.py`
  - `backend/app/api/chat.py`
  - `backend/app/api/openai_compat.py`
  - `backend/tests/test_rate_limit.py`
  - `backend/tests/test_openai_compat.py`
- Problem: Rate limiting is process-local and mostly tested only at the limiter class level.
- Acceptance criteria:
  - Production can use Redis-backed rate limiting.
  - Rate limit key includes tenant and principal/API-key context.
  - Chat and OpenAI-compatible endpoints return structured 429 responses.
  - Local/test mode can still use in-memory limiter.
- Test plan:
  - Add endpoint-level 429 tests with rate limiting enabled.
  - Keep deterministic unit tests for limiter backends.
- Docs to update:
  - `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`

## Progress Log

### 2026-10-20: STAB-010

- Status: `done`
- Summary:
  - Anonymous `/dashboard` requests redirect to `/login?next=...` when the `contexto_session` cookie is missing. Middleware and the dashboard layout share that check.
  - `setToken` writes the cookie. `signOut` removes the JWT, workspace scope keys, and the cookie.
  - `apiFetch` and `apiFetchNoContent` throw `ApiError` with a parsed `detail`. HTTP 401 calls `signOut` and the unauthorized handler (default: navigate to `/login`). HTTP 403 throws `ApiError` and leaves the session in place.
  - Login renders FastAPI `detail` as text. HTML documents and non-JSON bodies become a status fallback. `next` is accepted only when it starts with `/dashboard`.
  - A localStorage token from before this change has no cookie, so the next dashboard visit asks for sign-in again.
- Tests added:
  - `frontend/src/lib/api-client.auth.test.ts`
  - `frontend/src/lib/auth-route.test.ts`
  - `frontend/src/lib/auth.test.ts` (session cookie)
  - `frontend/src/app/login/login-error.test.ts`
  - `frontend/src/components/layout/sign-in-required.test.ts`
- Verification commands:
  - `cd frontend && npm run test -- src/lib/api-client.auth.test.ts src/lib/auth-route.test.ts src/lib/auth.test.ts src/app/login/login-error.test.ts src/components/layout/sign-in-required.test.ts src/lib/api-client.briefings.test.ts src/lib/api-client.connectors.test.ts src/hooks/use-tenant-context.test.ts`
  - `cd frontend && npx tsc --noEmit --pretty false --incremental false`
  - `cd frontend && npm run test` → 80 passed
- Docs updated:
  - `docs/STABILITY_HARDENING_BACKLOG.md`
  - `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`
  - `docs/engineering/issues.md`
  - `HANDOFF.md`
- Follow-up risks:
  - Existing browsers must sign in once so the session cookie is written.
  - 403 does not sign the user out. Callers still need to show `ApiError.detail`.
  - Next hardening candidate: STAB-011 (chat streaming failures). This slice does not change SSE.

### 2026-09-02: STAB-007

- Status: `done`
- Summary:
  - `/health` and `/health/live` stay process liveness and ignore dependency failures.
  - `/health/ready` now probes `config`, `postgres`, `qdrant`, `redis` (skipped when `USE_CELERY=false`), optional `chat_provider`, and the existing flag-gated `context_graph` check.
  - Chat LLM failure is reported but does not 503 readiness.
  - `APP_ENV=production` fails closed on placeholder `JWT_SECRET_KEY` or `AUTH_DISABLED=true` without echoing secret values.
  - Exception details redact credential URLs.
- Tests added:
  - Extended `backend/tests/test_health.py` (16 cases: live vs ready, infra fail, redis skip, optional LLM, production config, secret redaction)
- Verification commands:
  - `pytest tests/test_health.py -v`
- Docs updated:
  - `docs/STABILITY_HARDENING_BACKLOG.md`
  - `docs/AIR_GAPPED_DEPLOYMENT.md`
  - `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`
  - `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`
  - `docs/engineering/issues.md`
  - `AGENTS.md`
  - `HANDOFF.md`
- Follow-up risks:
  - Daily `APP_ENV=production` with `JWT_SECRET_KEY=change_me` will 503 `/health/ready` after this ships.
  - Next hardening candidate: STAB-010 (frontend route protection).

### 2026-08-13: STAB-004

- Status: `done`
- Summary:
  - API key create/list/revoke now require curator or admin (`INGEST_MINIMUM_ROLE`).
  - `project_id` on create must belong to the tenant (foreign/unknown → 422).
  - Added `DELETE /api/tenants/{tenant_id}/api-keys/{key_id}` (sets `is_active=False`).
  - `resolve_tenant_project` rejects project/tenant header mismatches for project-scoped keys (403); revoked keys already fail lookup (`is_active`).
  - Removed redundant chat-path scope checks that 403'd when project-scoped keys omitted `project_id` (scope now solely in `resolve_tenant_project`).
- Tests added:
  - `backend/tests/test_api_keys.py`
  - Extended `backend/tests/test_openai_compat.py` (revoked key + project scope header matrix)
  - Extended `backend/tests/test_api_chat_api_key.py` (project widen + omit project uses key scope)
- Verification commands:
  - `pytest tests/test_api_keys.py tests/test_openai_compat.py tests/test_api_chat_api_key.py -v`
- Docs updated:
  - `docs/STABILITY_HARDENING_BACKLOG.md`
  - `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`
  - `docs/AIR_GAPPED_DEPLOYMENT.md`
  - `AGENTS.md`
  - `HANDOFF.md`
- Follow-up risks:
  - Existing member-minted keys remain valid until revoked by a curator/admin.
  - Next hardening candidates: STAB-007 (liveness/readiness), STAB-010 (frontend route protection).

### 2026-08-13: STAB-006

- Status: `done`
- Summary:
  - Added `app/storage/path_safety.py` with `sanitize_storage_relative_path`, `resolve_under_root`, and `safe_extractall`.
  - `LocalStorage` resolves all save/get/delete paths under `{base}/{tenant_id}/{project_id}` and rejects absolute / `..` paths.
  - Document serve returns `400` on unsafe paths (including URL-decoded `%2e%2e` forms).
  - Source-code zip ingest validates members before extract; absolute and parent paths return `400`.
- Tests added:
  - `backend/tests/test_documents.py`
  - Zip-slip + upload-filename traversal cases in `backend/tests/test_api_ingest.py`
- Verification commands:
  - `pytest tests/test_documents.py tests/test_api_ingest.py::TestIngestSourceCodeZipSlip tests/test_api_ingest.py::TestIngestDocumentPathTraversal -v`
- Docs updated:
  - `docs/STABILITY_HARDENING_BACKLOG.md`
  - `docs/engineering/issues.md`
  - `HANDOFF.md`
- Follow-up risks:
  - Next hardening candidates: STAB-007 (liveness/readiness), STAB-010 (frontend route protection).

### 2026-07-15

- Created backlog framework from stability review.
- Initial priorities focus on fail-closed security boundaries, tenant isolation, operational health, connector job stability, frontend failure visibility, and CI coverage.

### 2026-08-06: STAB-001 / STAB-002 / STAB-003

- Status: `done`
- Summary:
  - STAB-001: connector OAuth authorize now requires auth + tenant access; callback uses signed expiring OAuth state (`connector_oauth`) and re-checks tenant membership before connector creation.
  - STAB-002: GitHub and Jira webhooks now enforce fail-closed verification outside local env; added `APP_ENV` and production secret guardrails.
  - STAB-003: OIDC now validates ID token claims/signature/nonce and uses short-lived exchange code redirect (`?code=`) instead of exposing JWT via `?token=`.
- Tests added:
  - `backend/tests/test_connectors_oauth.py`
  - `backend/tests/test_webhooks.py`
  - `backend/tests/test_oidc.py`
  - `backend/tests/test_automation_runner.py`
  - `backend/tests/test_incident_memory.py`
  - `backend/tests/test_automation_dispatch.py`
- Verification commands:
  - `pytest tests/test_connectors_oauth.py tests/test_webhooks.py tests/test_oidc.py -v`
  - `pytest tests/test_incident_memory.py tests/test_local_health.py tests/test_api_automations.py tests/test_automation_dispatch.py tests/test_automation_runner.py tests/test_agents.py -v`
  - `pytest tests/test_api_auth.py tests/test_api_connectors.py -v`
- Docs updated:
  - `docs/CONNECTOR_EXTENSION.md`
  - `docs/OIDC_SSO.md`
  - `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`
- Follow-up risks:
  - OIDC exchange code is short-lived but currently stateless; STAB-013/STAB-014 follow-ups can add replay telemetry/rate controls if needed.

## Future Agent Completion Template

Use this format when updating an item:

```markdown
### YYYY-MM-DD: STAB-XXX

- Status: `done` | `blocked` | `in_progress`
- Summary:
- Tests added:
- Verification commands:
- Docs updated:
- Follow-up risks:
```
