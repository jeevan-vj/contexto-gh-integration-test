# Project Status

Current branch: `cursor/phase-0-trust-isolation-54e0` (Phase 0 PR). Base `39e0521`.

## Phase 0 trust, isolation, and sync hygiene (2026-12-21)

- `project_members` limits a non-admin who has any row to those projects. Admins and members with zero rows still see the whole tenant. Qdrant `project_ids` and Neo4j `_visible()` `$allowed_project_ids` enforce the same set. Decision: [ADR-0009](docs/architecture/ADR-0009-project-acl-audit-and-kg-retirement.md). Alembic `0011_project_acl_audit`.
- Append-only `audit_log` plus admin `GET /api/audit`. PUT and DELETE return 405. Chat, sync, webhook, automation, incident approval, and Jira comment writes record a row.
- `JiraSyncer.sync_incremental` indexes `jira:issue_created` / `jira:issue_updated` immediately and does not move the poll cursor.
- Postgres LLM KG (`backend/app/kg/`, `rag_kg_enabled`, `kg_*` tables) is removed. Neo4j `context_graph` and `rag_context_graph_enabled` stay.
- Next prompt: “Review the Phase 0 PR. Apply Alembic 0011 on the dev database before using project ACLs or the audit log there. Do not start Phase 1 retrieval work until this PR is merged.”

## Previous status

Current branch at the previous handoff: `main`. The checkout contained unrelated staged and unstaged work. No harness commit or deployment.

## OpenBot adaptation (2026-12-22, uncommitted)

- Base `22ebdd3`. [Plan and evidence](docs/OPENBOT_ADAPTATION_PLAN.md): 2/5 tasks implemented locally (40%), 0/5 cleared for release. OB-01 checks current task membership before recall. OB-02 tests serialized provider requests. The AI suite now runs both test files.
- Passed: 26 focused tests, four development memory probes, 232 deterministic suite checks, 53 streaming and replay tests, 16 property tests, Ruff and import contracts. Counts overlap. No formal factory approval, hosted CI or full MSP and consultancy runs.
- Blocked: full backend 1,545 passed, seven failures in the staged factory workflow tests, eight opt-in Apex skips. Separate `llama3.2:1b` run pending at handoff (`/tmp/ob-apex.xml`). Browser 5/7: briefings lacked a project checkbox and chat performance expected a Create project button. ShopMax passed but only 3/8 inline references matched the saved citations. See the plan for the stricter criterion.
- Next prompt: “Reproduce the ShopMax saved citation mismatch in a failing test. Reconcile the factory checks and browser fixtures with their owners, then rerun final verification. Hold OB-03 for BOT-001, BOT-004 and ADR-0008 acceptance. Require a connector authority ADR before OB-04.”

## Verification foundation (2026-12-21, uncommitted)

- [Strategy](docs/verification/STRATEGY.md), [matrix](docs/verification/ACCEPTANCE_MATRIX.md) and [scenarios](docs/verification/SCENARIOS.md). Coverage ownership: 31/31 mapped, not implemented. ADR-0008 remains proposed. No app feature or schema changes.
- `scripts/verification/verify.py`, five project skills, `/verify-slice`, a development Playwright profile and `.github/workflows/verification.yml` cover impact planning and deterministic evidence. Keep the ADR and matrix together. Use a stable worktree for validation.
- Local checks: five gate fixtures, runner Ruff, 85 focused backend tests, 121 Vitest tests, TypeScript and discovery of seven browser tests. A negative BOT-001 run rejected unrelated passing tests. Live browser, worker, model, full backend and hosted CI checks remain unverified. No branch protection changes.
- Next prompt: “Run the verification workflow against the proposed PR base, inspect the independent evidence, and confirm the required checks before starting BOT-001.”

## Task-scoped conversation memory EKR-033 (2026-12-19, uncommitted)

- New `Task` scope under project and a nullable `ChatSession.task_id`. A completed turn in a task-scoped scoped session auto-summarizes the session into one `conversation_memory` Qdrant chunk keyed by `task_id` (off the request path, in a daemon thread). Later sessions on the same task recall it through `retrieve`; recall is strictly task-scoped (excluded from the project-wide query, pulled only by a dedicated `task_id` query), team-shared within tenant/project, and ranked below approved `resolved_incident`. Decision: [ADR-0007](docs/architecture/ADR-0007-task-scoped-conversation-memory.md). Backlog: EKR-033. Contract: `docs/API.md` (Tasks).
- Alembic `0010_tasks` (tasks table + `chat_sessions.task_id`); runtime backfill `_ensure_task_tables` / `_ensure_chat_session_columns`. Not applied to any DB yet. `conversation_memory` added to the citation `source_type` literal, synthesis label (`prior_conversation`) and the frontend union.
- New routes: `POST/GET/PATCH /api/tasks`; `task_id` on session create/patch. New search filters `task_id` / `exclude_source_types` in `app/vectordb/search.py`.
- Verification: backend `pytest -q` 1509 passed / 14 skipped (incl. `tests/test_task_conversation_memory.py` 15), ruff and lint-imports clean; frontend vitest 121 passed, `tsc --noEmit` clean.
- Live round-trip on the dev stack (:8100 + dev Qdrant :6334), Alembic `0010` applied to dev Postgres :5433: a completed task-scoped turn wrote `conversation_memory_15` keyed by `task_id=1` (log `conversation_memory_vectorized upserted_count=1`; summary via Ollama took ~75s after `done`); a second task had none. `retrieval_node` recalled it for `task_id=1` (dedicated query, score 0.79) and returned nothing for a different task or an untasked session (general query excludes `conversation_memory`). Scripts: `/tmp/verify_task_memory.py`, `/tmp/verify_retrieval_scope.py`. Leftover dev test data: tenant 2 project 15, tasks 1-2, session 15, one Qdrant chunk.
- Not run: browser UI (no task UI exists this slice). Open: apply Alembic `0010` on prod before using it there; summarization adds a slow local-model call per completed task turn; retention/expiry of `conversation_memory` deferred (EKR-017); no memory-library UI yet.

## Chat streaming hardening STREAM-002 to STREAM-011 (2026-12-18, uncommitted)

- All backlog items in `docs/CHAT_STREAMING_HARDENING_BACKLOG.md` are `done`. Runs now outlive the HTTP response: placeholder rows with `run_id` and terminal `status`, a sequenced run log (Redis with Celery on), `GET /api/chat/runs/{id}/events` reattach, `POST .../cancel`, a 30 s disconnect grace. Decision: [ADR-0006](docs/architecture/ADR-0006-chat-run-decoupled-from-response.md). Contract: `docs/API.md#chat`. Alembic `0009_chat_message_run_status`, applied on dev 5433 only.
- Browser pass on :3100 found four bugs, all fixed with tests: a `has_sufficient_evidence` stream leak from qwen3.5, a false "Revised" note, a duplicate error bubble, and Retry dropping the question. See `docs/engineering/issues.md`.
- Verification: backend 1479 passed / 14 skipped, properties 16, ruff and lint-imports clean, Redis backend test on dev 6380; frontend vitest 121, `tsc` clean. Live: Stop, reload resume, second tab, failure and Retry, `Last-Event-ID` replay, 404 for unknown runs. Not live: `answer_reset`, PII redaction, `disconnect_timeout`, `server_restart`.
- Production Redis 6379 may hold `chat:run:*` keys written by test runs before `tests/conftest.py` got dead Redis URLs. Inspect with `redis-cli -p 6379 --scan --pattern 'chat:run:*'` before deleting.
- 2026-12-19: two qwen3.5 fixtures recorded (`ollama_qwen_recorded*.ndjson`) with invariant tests; `contexto ask` cancels the server run on Ctrl+C.
- Open: deploy needs Alembic 0009 on production; production Redis cleanup above.
- Dev stack running from `./start-dev.sh` in an agent shell (log `/tmp/contexto-dev-stack.log`). It stops when the session ends.

## Directed context-graph retrieval (2026-12-15, uncommitted)

- Retrieval no longer walks `BELONGS_TO`. An incident expands through `SUPPORTED_BY`, and through `RESOLVED_BY` to the approved evidence. That path returns root-cause titles, action titles, and the verification summary on the evidence item and on the chat badge. Rank fusion keeps those facts when the same chunk is also a vector hit. Citations stay Qdrant fields. Daily `RAG_CONTEXT_GRAPH_ENABLED` stays false.
- Spec: `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`. The project-hub walk is in `docs/engineering/issues.md`.
- Verification: `tests/test_context_graph_retrieval.py` 5 passed (overlap keeps facts; session message keeps them). `frontend` vitest `src/stores/chat-stream-store.test.ts` 2 passed. Earlier recall and Neo4j suites on Bolt `:7688` stayed green. Not run this pass: full backend suite, `ruff` on the whole tree, `lint-imports`.
- Browser proof on `:3100`, Alder Civic / Rates Notice Portal, reloaded session: badge `Context graph · 14 linked`, previous resolution `WEBHOOK_REPLAY_WINDOW_SEC=300 is shorter than the new 360 second provider retry`, approved fix starts `Set WEBHOOK_REPLAY_WINDOW_SEC=420`. Screenshots: `/tmp/contexto-ui-e2e/graph-nl3104-badge.png` and `graph-nl3104-full.png`. The `llama3.2:1b` answer text still misstates the March window. The badge is the graph.

## Consultancy demo walk (2026-12-15, uncommitted)

- Dev-only Northline / Alder Civic engagement is the incident-memory verification. Rerun from `docs/eval/CONSULTANCY_DEMO.md`. `python scripts/seed_consultancy_demo.py --check` (through `dev-env.sh`) asserts the index and does not write. `--expect-approval` asserts the NL-3104 resolution and its graph link. Live run on 2026-12-15: `ok true`, tenant 13, project 14, `graph_resolved_by true`. Rules: `backend/tests/test_consultancy_demo_check.py` (7 passed).
- First chat (`llama3.2:1b`, Pipeline) cited NL-2208, CHG-441, and KI-017. Human approval saved NL-3104 into incident memory. A later chat cited `resolved_incident_2` and related it to the March change. Neo4j has NL-3104 `RESOLVED_BY` the approval. The context graph badge did not show, and the small model did not restate window 420.
- Verifier no longer crashes when an unsupported claim is an object (`_claim_text` in `app/agents/verify.py`). That was not the live failure: `gpt-4o-mini` 429s on this API key, and `qwen3.5` / `llama3` hung. Details: `docs/engineering/issues.md`.
- Verification: `pytest tests/test_verify.py` 10 passed; ruff on `app/agents/verify.py`, `tests/test_verify.py`, and `scripts/seed_consultancy_demo.py`. Not run: full backend suite. No commit.

## Connector delete purges evidence (2026-12-15, uncommitted)

- `DELETE /api/connectors/instances/{id}` removes the instance's Qdrant points (`metadata.connector_instance_id`, tenant and project scoped) before the row; 503 and the row kept if Qdrant fails. GitHub and Azure DevOps code chunks now carry the instance id. No schema change. Details and limits: `docs/CONNECTOR_EXTENSION.md` "Fixed: deleting an instance left its evidence".
- Tests no longer reach production Qdrant: `tests/conftest.py` points `QDRANT_URL` at an unroutable port, and two `test_hybrid_search.py` tests that issued real deletes to :6333 now mock the delete client (`docs/engineering/issues.md`).
- Verification: backend suite 1295 passed, 12 skipped; ruff and import contracts pass; E2E check 39 of 39 on the dev stack.
- Browser check on :3100 passed sync, chat with sources, and disconnect purge. Fixed the stale disconnect confirm text and silent delete failures. API datetimes now serialize with `+00:00` (`UtcDatetime` in `app/models/schemas.py`), which fixed the 13h offset in UTC+13. Open: no resume control for paused instances, ingestion-jobs banner ignores connector syncs, README cited twice. Details: `docs/CONNECTOR_EXTENSION.md` "Browser check on :3100".
- Rerun the browser check with the skill `.cursor/skills/contexto-browser-verification/SKILL.md` (12 steps, each with a backend assertion) and `backend/scripts/e2e_ui_fixture.py` (`seed`, `activate`, `count`, `cleanup`, refuses non-dev ports). Linked from `/verify-slice` step 5.

## GitHub connector end-to-end check (2026-12-15, commit `7e992e1`)

- `backend/scripts/e2e_connector_github.py`: real sync of `jeevan-vj/kids-chess-teacher` on the dev stack with expectations read from the GitHub API first. Checks: completed attempts, exact source names in Qdrant, tenant and project payload, no cross-tenant points, a cited chat answer, stable counts on re-sync, single task delivery, delete cleanup. Details and the payload contract: `docs/CONNECTOR_EXTENSION.md` "GitHub connector end-to-end check".
- Dev stack changes: dev DB upgraded from `0005` to `0008`; the dev worker and beat run from agent background shells, logging to `/tmp/contexto-dev-worker.log` and `/tmp/contexto-dev-beat.log`. They stop when the agent session ends; restart with `./start-dev.sh`.

## Connector framework CF-6 (2026-12-15, commit `743d4cd`)

- Native `ConfluenceConnector` (`backend/app/connectors/native/confluence.py`): per-space cursors (legacy cursors reused), checkpoints on the provider's relative `_links.next` path (foreign links rejected), slim page-ID listing for pruning with moved and trashed pages counted as missing. Jira moved to `POST /rest/api/3/search/jql` (`page_token` checkpoint). Shared Atlassian code in `native/atlassian.py`. Legacy Confluence syncer is a webhook stub; `BaseSyncer._run_scoped_delta_sync` removed. New setting `CONNECTOR_CONFLUENCE_REQUESTS_PER_SECOND`. No schema change. Details: `docs/CONNECTOR_EXTENSION.md` "Connector framework native Confluence and Jira enhanced search".
- Verification: backend suite 1287 passed, 12 skipped; ruff and import contracts pass. Not run: live Confluence or Jira Cloud site.
- The CF-1 to CF-6 connector framework plan is complete. Open follow-ups: heartbeat column for long attempts (`SYNC_STALE_AFTER`), fence on the manual sync endpoint, limiter for GitHub, Slack and Azure DevOps.

## Connector framework CF-5 (2026-12-15, commit `66e9b7f`)

- Shared per-credential API budget (`app/connectors/rate_limit.py`, Redis with Celery on) used by every Graph request and native Jira call; a 429 `Retry-After` pauses all workers on that credential. `GraphTokenProvider` renews tokens before expiry, refreshes delegated tokens under a per-instance lock and persists the rotated refresh token encrypted. Fixed delegated Graph tokens never refreshing (`docs/engineering/issues.md`). New settings `CONNECTOR_GRAPH_REQUESTS_PER_SECOND`, `CONNECTOR_JIRA_REQUESTS_PER_SECOND`. No schema change. Details: `docs/CONNECTOR_EXTENSION.md` "Connector framework API budget and Graph tokens".
- Verification: backend suite 1270 passed, 12 skipped (Redis Lua test ran against dev Redis :6380); ruff and import contracts pass. Not run: live Microsoft tenant, live Jira.

## Connector framework CF-4 (2026-12-15, commit `6f23ab4`)

- Beat `check_for_pruning` every 300s enqueues `prune_connector_instance` on `connector_prune`. Prunes hold the instance lock as `prune` sync logs, record why they skipped, and retry after 1 hour. Index workers no longer prune; the Celery-off inline path still does. Prune and webhook rows no longer affect resume, backoff or cancel. No schema change. Details: `docs/CONNECTOR_EXTENSION.md` "Connector framework prune task".
- Verification: backend suite 1237 passed, 12 skipped; ruff and import contracts pass. Not run: live Beat and worker with Redis.
## Connector framework CF-3 (2026-12-15, commit `2720994`)

- Beat `check_for_connector_runs` every 60s with per-instance `should_sync` (refresh, jitter, failure backoff), a Redis lock and fences. Stop signal on `sync_logs.cancel_requested_at` with `POST /api/connectors/instances/{id}/sync/cancel`; canceled attempts keep their checkpoint. Five connector queues. Frontend stop button and `canceled` status. Fixed a hang when a legacy slice closed with a full queue. Alembic `0008_sync_cancel_requested`. Details and risks: `docs/CONNECTOR_EXTENSION.md` "Connector framework scheduler and stop signal".
- Verification: backend suite 1213 passed, 12 skipped; ruff and import contracts pass; Alembic 0008 up, down, up on scratch SQLite; frontend vitest 99 passed, `tsc --noEmit` clean. Not run: live Celery Beat and worker with Redis, browser check of the stop button.
## Connector framework CF-2 (2026-12-15, commit `0cb1f58`)

- Fetch and index are separate stages. With Celery on, batches go to `connector_doc_batches` and `index_connector_batch` on the `connector_index` queue; the last index task finalizes the attempt. Inline indexing remains for `USE_CELERY=false`. Backpressure, tenant re-check per batch, retry exhaustion that drops the checkpoint, and a stall guard against worker-slot deadlock. Alembic `0007_connector_doc_batches`. Details: `docs/CONNECTOR_EXTENSION.md` "Connector framework index queue".
- Verification: batch and task suites 20 passed (3 runs); backend suite 1172 passed, 12 skipped; ruff and import contracts pass; Alembic 0007 up, down, up on scratch SQLite. Not run: live Celery worker with Redis.
## Connector framework CF-1 (2026-12-15, commit `360dec7`)

- Onyx-style runtime in `backend/app/connectors/framework/` (ADR-0005, `docs/CONNECTOR_FRAMEWORK_SPEC.md`). Full syncs from Celery and the API fallback now run `run_connector_sync()`: checkpointed attempts in `sync_logs`, staged cursors applied on completion, failures in `connector_sync_errors`. Jira is native (`app/connectors/native/jira.py`) with slim-listing pruning confirmed per issue. Other syncers run through `LegacySyncerConnector`. GitHub repos are checkpoint units, which fixes the per-repo lock conflict. Alembic `0006_connector_framework`.
- Verification: framework and native Jira suites 73 passed; backend suite 1152 passed, 12 skipped; ruff and import contracts pass; Alembic 0006 upgrade and downgrade on scratch SQLite. Not run: live Jira, Celery worker, frontend.
- Details and known risks: `docs/CONNECTOR_EXTENSION.md` "Connector framework runtime".

## Static guardrails slice (2026-12-15, commits `228f900`, `da1fcd8`)

- Ruff and import-linter now run in CI and in `backend/tests/test_static_contracts.py`. Config, baseline and problems found: `docs/AI_DEVELOPMENT_WORKFLOW.md` entry "2026-12-15: Deterministic guardrails before rule text".
- Verification: `ruff check app tests` passed; `lint-imports` 3 contracts kept; backend `pytest -m "not neo4j and not integration"` 1036 passed, 8 skipped. CI itself not run (no push).
- Next: move the six baselined Qdrant callers behind `app/vectordb` with a required tenant scope type, then make the EKR-022 recall suite and two-tenant isolation check CI gates.

## Property-based tests slice (2026-12-15, uncommitted)

- Hypothesis suite in `backend/tests/properties/` found and fixed two bugs: `|` in repo names collided source keys (now 422 / `ValueError`), and a split citations marker leaked into the live stream (now held back). See `docs/engineering/issues.md` and the decision log entry in `docs/AI_DEVELOPMENT_WORKFLOW.md`.
- Verification: ruff and import contracts pass; `HYPOTHESIS_PROFILE=ci` backend suite 1053 passed, 8 skipped; `deep` profile 15 properties at 2,000 examples passed. CI not run.
- Next: stateful property for connector delta reconciliation; fast-check for frontend SSE parsing.

## Contexto harness (2026-12-14)

Milestone: external access and grounded incident recall. CLI and MCP process checks passed. The local model passed 4 of 8 Apex cases (50%). Keep human review for fix plans.

- [CLI](docs/CLI.md) automation uses the completed answer. [MCP](docs/AIR_GAPPED_DEPLOYMENT.md#connect-another-harness) keeps logs off the protocol stream. See [engineering notes](docs/engineering/issues.md).
- The graph retrieves explicit historical lookups, keeps longer ticket excerpts, limits citations to prompt evidence and checks [scoped comparisons](docs/AGENT_MODES.md#scoped-comparisons-2026-12-14).
- Verification: backend 914 passed, 12 skipped; CLI 31 passed. Python syntax and import checks passed. The separate [Apex run](docs/eval/ENTERPRISE_MSP_DEMO.md#local-results-2026-12-14) passed all scope checks but failed Q2, Q3, Q4 and Q8. No live connectors, approval round trip, daily instance or end-to-end HTTP model run.
- Preserve the existing Apex manifest and untracked payment fixtures together. The HTTP runner rejects pending jobs but does not wait for completion (EKR-021). Source matching does not prove claim support (EKR-006/007).

### EKR-022 offline recall suite (2026-12-14, done)

- `data/apex-msp-scenario/recall_cases.json` holds 8 synthetic cases with correct and incorrect controls. `backend/app/eval/incident_recall.py` scores recall, facts, forbidden claims, citations, abstention and scope separately. Run `python -m app.eval.incident_recall --out <file>` from `backend/`.
- Validated in factory run `20261214-ekr-022` by a fresh validator: all 8 contract rows exit 0, `Verdict: PASS`, handoff gate exit 0. The tests caught all 7 evaluator mutations. Details and follow-up risks are in the EKR-022 progress log entry in `docs/ENTERPRISE_KNOWLEDGE_READINESS_BACKLOG.md`.
- Offline only. It scores supplied responses and does not run retrieval or a model. The Apex HTTP runner and the eight Apex checks are unchanged.

### EKR-021 ingest completion gate (2026-12-14, done)

- `backend/scripts/e2e_enterprise_msp.py` starts chat queries only after every manifest entry reports `completed`. Failed, denied, unreadable, unknown and timed-out jobs set `queries_blocked`, record a reason and exit 1. `coverage` compares the report to the manifest.
- Validated in factory run `20261214-ekr-021`: 8 contract rows exit 0 including a live `:8100` ingest-only run (18 of 18, 16 observed `queued` first), `Verdict: PASS`, handoff gate exit 0. The live check needs `ASYNC_INGEST_ENABLED=true` and a Celery worker. See the EKR-021 progress log entry in the backlog.

### EKR-005 repository-qualified source identity (2026-12-14, done)

- Source-code points carry `source_key = provider|repo|relative_path`. Point IDs, stale-revision deletion and the delete-before path use it, so two repos with the same path no longer overwrite each other. Non-code IDs are unchanged. Citations now return `repo`. Git-URL ingest records owner-qualified names (`acme/api`). `delete_chunks_by_repo` takes `repo_provider`.
- Validated in factory run `20261214-ekr-005`: 10 contract rows exit 0 including a live contexto-dev Qdrant check, `Verdict: PASS`, handoff gate exit 0, 31 of 31 mutations caught. Decision 7 in `docs/CONNECTOR_EXTENSION.md`; reindex steps in `docs/EMBEDDING_OPS.md`.
- Before promoting to the daily instance: run `backend/scripts/cleanup_legacy_source_code_points.py --dry-run`, then resync repositories. Follow-ups are in the EKR-005 progress log entry.

### EKR-006 citation chunk identity (2026-12-14, done)

- Citations carry `id` (Qdrant point ID). Assistant traces store `cited_chunk_ids` and `retrieved_chunk_ids`. Session drafts list cited IDs only. Approval returns 422 for evidence the session never retrieved and replaces client citations with the persisted copy.
- Scope hardening: `/api/chat` and `POST /api/sessions` reject a tenant or project that does not match. The chat UI clears the open session on workspace switch, and the context selector no longer keeps the previous tenant's project.
- Validated in factory run `20261214-ekr-006` (fresh reviewer and validators, handoff gate exit 0). The browser E2E on `:3100` / `:8100` showed one cited chunk carried through chat, draft, Postgres, `resolved_incident` and Neo4j `SUPPORTED_BY` (`proof/e2e/`). Details are in the EKR-006 progress log entry and `docs/engineering/issues.md`.

### EKR-001 and EKR-004 validated (2026-12-19, done, uncommitted)

- EKR-001 (`20261109-ekr-001`): a fresh validator passed every row after a one-sentence wording fix in `docs/engineering/issues.md`. The first validator had failed only on the DOCS keyword grep. Code is unchanged from `9d2c012`.
- EKR-004 (`20261219-ekr-004`): the reviewer and two validator reruns found Azure DevOps data-loss paths, each fixed test-first in `backend/app/connectors/syncers/azure_devops.py`. The cursor is saved only when no project fails. A failed wiki page tree fails the project. A `404` page tree or a wiki entry without an `id` skips wiki reconciliation. Reconciliation covers only enabled `source_types`. The final fresh validator passed 7 of 7 rows (131 connector tests) and the handoff gate exits 0. `docs/CONNECTOR_EXTENSION.md` Decision 3a now describes the framework prune path.
- Open follow-ups: Azure DevOps and GitHub delete repo code chunks before cloning; Azure DevOps never reconciles after its first cursor and shares one cursor across projects; the `backend/app/config.py` comment still cites the unused `full_reconcile_interval_hours` key (file has another session's edits); concurrent registration with one new tenant name returns `500`.

Next harness prompt: “/factory-run Implement EKR-007 only from `docs/ENTERPRISE_KNOWLEDGE_READINESS_BACKLOG.md`. EKR-006 is done. Citation IDs are now persisted end to end; build on `cited_chunk_ids`. Check the other session's uncommitted chat-runs work (ADR-0006) for overlap first. Stop for plan confirmation.”

## Previous milestone (2026-11-16)

Current milestone: Enterprise knowledge readiness Wave 0 (P0 access and data integrity)

Completion percentage: EKR-001 and EKR-004 implemented and unit-tested; EKR-002, EKR-003, EKR-005 planned

---

## Completed in Wave 0

- **P0 plan** for EKR-001 to EKR-005, with decisions and extra scope written into `docs/ENTERPRISE_KNOWLEDGE_READINESS_BACKLOG.md`.
- **EKR-001**: self-registration can no longer join an existing tenant (`409 Tenant name already exists`). Docs updated.
- **EKR-004**: Jira/Confluence delta syncs no longer delete unchanged evidence. Per-scope cursors, reconciliation only after a complete listing, periodic snapshot (`CONNECTOR_FULL_RECONCILE_INTERVAL_HOURS`, default 24). Azure DevOps and OneNote reconcile only what they listed. See `docs/CONNECTOR_EXTENSION.md` Decision 3a.

---

## Verification (2026-11-16)

**Passed**

- `pytest tests/test_api_auth.py -q` -> 14 passed
- `pytest tests/test_connector_delta_reconciliation.py tests/test_connector_delta.py -q` -> 24 passed (all 19 reconciliation tests failed first)
- Connector regression set -> 53 passed
- `pytest -q` (backend) -> 880 passed, 4 skipped
- `uvx ruff check --select F,E9` on touched files -> clean

**Not run**

- Independent validator session for EKR-001 and EKR-004
- Live Jira/Confluence sync against a real instance
- Daily instance on `:3000`

---

## Outstanding tasks

1. Run an independent validator for EKR-001 and EKR-004, then mark them `done` in the backlog.
2. EKR-005: repository-qualified `source_key` for source code (plan in backlog; also fix synthesis `repo` read and `_derive_repo_name`).
3. EKR-002: shared `require_project_in_tenant`, `404` for foreign projects, checks on all ingest/session/connector/chat-session writes, background rechecks.
4. EKR-003: `chat_attachments` table (migration `0006`), ID-based authorization, containment guards, cleanup on session delete. Depends on EKR-002.

---

## Important decisions

- ADR-0001 boundary unchanged. Role "bots" were discussed and deferred: personas over the existing constrained graph, after EKR-006/EKR-011.
- EKR-004: one cursor per Jira project / Confluence space; reconcile only a scope fetched without a cursor that finished cleanly.
- EKR-002: foreign project returns `404`.
- EKR-003: legacy URL-only attachments render in history but are refused as new input.

---

## Current risks

- First sync after deploying EKR-004 is a complete snapshot per instance. It re-ingests items the old bug deleted and runs longer.
- A Jira project whose comment endpoint returns a persistent `403` now fails every run and holds its cursor.
- `/api/chat` still reads attachments across tenants until EKR-003 lands.

---

## Important files

- `backend/app/connectors/delta.py`, `backend/app/connectors/syncers/base.py`
- `backend/app/connectors/syncers/{jira,confluence,azure_devops,onenote}.py`
- `backend/tests/test_connector_delta_reconciliation.py`
- `backend/app/api/auth.py`, `backend/app/security/membership.py`

---

## Database changes

- None. `ConnectorInstance.sync_cursor` JSON gains `scope_cursors` and `last_full_snapshot_at` for Jira/Confluence.

---

## Next Wave 0 prompt

Implement EKR-005 only from `docs/ENTERPRISE_KNOWLEDGE_READINESS_BACKLOG.md`. Claim it, write failing tests in `backend/tests/test_source_identity.py` first, and do not touch connector reconciliation (EKR-004) or scope validation (EKR-002).
