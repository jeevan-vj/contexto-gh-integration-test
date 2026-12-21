# Migrations

## 2026-12-21: Project ACLs, audit log, drop Postgres LLM KG (Phase 0)

**Alembic:** [`backend/alembic/versions/0011_project_acl_audit_drop_kg.py`](../backend/alembic/versions/0011_project_acl_audit_drop_kg.py)

- New table `project_members` (`user_id`, `project_id`, `tenant_id`, unique `(user_id, project_id)`). A non-admin with any row in a tenant can read only those projects. Admins, and members with zero rows, keep tenant-wide access. No backfill: existing installs stay open until a membership is assigned.
- New append-only table `audit_log` (`actor_id`, `initiator_kind`, `action`, `tenant_id`, `project_id`, `resource_type`, `resource_id`, `metadata`, `created_at`). SQLAlchemy and database triggers reject updates and deletes. `GET /api/audit` is the only HTTP method.
- Drops `kg_entity_chunks`, `kg_relations`, and `kg_entities`. The Neo4j context graph is unchanged.
- Runtime backfill: `_ensure_project_acl_tables()` in [`backend/app/models/db.py`](../backend/app/models/db.py) for local databases that skip Alembic. `init_db()` no longer creates the Postgres KG tables.

**Apply:**

```bash
cd backend && alembic upgrade head
```

## 2026-12-19: Tasks and task-scoped chat sessions (EKR-033, ADR-0007)

**Alembic:** [`backend/alembic/versions/0010_tasks.py`](../backend/alembic/versions/0010_tasks.py)

- New table `tasks` (`tenant_id` NOT NULL, `project_id` nullable, `title`, `status` default `open`, `created_by_user_id`, timestamps) with indexes on `tenant_id`, `project_id`, `status`, `created_by_user_id`.
- `chat_sessions.task_id` (`INTEGER`, nullable, FK `tasks.id` `ON DELETE SET NULL`, indexed `ix_chat_sessions_task_id`). Null means the session is not task-scoped and behaves as before.
- Runtime backfill: `_ensure_task_tables()` (table) and `_ensure_chat_session_columns()` (column) in [`backend/app/models/db.py`](../backend/app/models/db.py) for local DBs that skip Alembic.
- Enables auto `conversation_memory` recall keyed by `task_id` (ADR-0007). No Qdrant schema change; `conversation_memory` chunks reuse the shared collection with `task_id` in the payload.

**Apply:**

```bash
cd backend && alembic upgrade head
# or restart backend so init_db() runs _ensure_task_tables / _ensure_chat_session_columns
```

## 2026-12-18: Durable chat turns (STREAM-004, STREAM-008)

**Alembic:** [`backend/alembic/versions/0009_chat_message_run_status.py`](../backend/alembic/versions/0009_chat_message_run_status.py)

- `chat_messages.status` (`VARCHAR(16)`, NOT NULL, server default `completed`): `streaming`, `completed`, `interrupted` or `failed`. Existing rows become `completed`.
- `chat_messages.run_id` (`VARCHAR(36)`, nullable, indexed `ix_chat_messages_run_id`). Both rows of a turn share it; the reattach and cancel routes look up the assistant row by it.
- Runtime backfill: `_ensure_chat_message_columns()` in [`backend/app/models/db.py`](../backend/app/models/db.py).
- History, prompts, drafts and chat ingestion read only user rows and `completed` assistant rows (`VISIBLE_IN_HISTORY` in `backend/app/api/chat_persistence.py`).
- Applied on the dev Postgres (5433) by `./start-dev.sh` on 2026-12-18: `0008_sync_cancel_requested -> 0009_chat_message_run_status`. Production is not migrated until `./scripts/deploy-prod.sh`.

## 2026-12-15: Sync stop signal (CF-3)

**Alembic:** [`backend/alembic/versions/0008_sync_cancel_requested.py`](../backend/alembic/versions/0008_sync_cancel_requested.py)

- `sync_logs.cancel_requested_at` (nullable). Set by `POST /api/connectors/instances/{id}/sync/cancel`; the fetch loop reads it before every slice and batch.
- `SyncLog.status` gains the value `canceled` (no constraint change; the column is a string).
- Runtime backfill: `_ensure_connector_framework_columns()`.
- Verified on scratch SQLite (`init_db()` with the column dropped, stamped at 0007): `upgrade` adds the column, `downgrade 0007_connector_doc_batches` drops it through batch mode, `upgrade` adds it again.

## 2026-12-15: Connector staged batches (CF-2)

**Alembic:** [`backend/alembic/versions/0007_connector_doc_batches.py`](../backend/alembic/versions/0007_connector_doc_batches.py)

- New table `connector_doc_batches` (`sync_log_id` and `connector_instance_id` with cascade delete, `tenant_id`, `batch_num`, `payload_json`, `created_at`; unique `(sync_log_id, batch_num)`). Rows exist only while a batch waits for the `connector_index` queue; the index task deletes each row after success.
- Runtime backfill: `_ensure_connector_framework_columns()` creates the table when missing.
- Verified on a scratch SQLite DB bootstrapped with `init_db()` and stamped at 0006: `upgrade` creates the table and indexes, `downgrade 0006_connector_framework` drops it, `upgrade` recreates it. A fresh `alembic upgrade head` on an empty DB fails at 0001 because the chain assumes `init_db()` created the base tables; that predates CF-2.

## 2026-12-15: Connector framework attempts (CF-1)

**Alembic:** [`backend/alembic/versions/0006_connector_framework.py`](../backend/alembic/versions/0006_connector_framework.py)

- `sync_logs`: adds `window_start`, `window_end`, `config_hash`, `checkpoint_json`, `pending_cursor_json`, `fetch_completed_at`, and integer counters `docs_fetched`, `failure_count`, `batches_queued`, `batches_done` (NOT NULL, server default 0).
- `connector_instances`: adds `refresh_freq_seconds`, `prune_freq_seconds`, `last_pruned_at` (nullable; null means the global interval).
- New table `connector_sync_errors` (document and entity failures per attempt, `resolved_at` set when a later attempt succeeds).
- Runtime backfill: `_ensure_connector_framework_columns()` in [`backend/app/models/db.py`](../backend/app/models/db.py).
- Existing `sync_logs` rows have no window or checkpoint, so the first framework attempt per instance starts with an open window. Jira keeps its per-project cursors in `connector_instances.sync_cursor`, so it does not relist.
- Verified on a scratch SQLite DB: `upgrade 0005 -> 0006` adds the columns and table; `downgrade` removes them.

**Apply:**

```bash
cd backend && alembic upgrade head
# or restart backend so init_db() runs _ensure_connector_framework_columns
```

## 2026-08-16 — IncidentResolution session capture

**Alembic:** [`backend/alembic/versions/0005_incident_resolution_session.py`](../backend/alembic/versions/0005_incident_resolution_session.py)

- Makes `automation_run_id` and `connector_instance_id` nullable so chat-approved resolutions can exist without a connector run.
- Adds nullable `session_id` FK to `chat_sessions`.
- Unique `(tenant_id, session_id)` where `session_id IS NOT NULL`.
- Runtime backfill also lives in `_ensure_incident_resolution_table()` for local DBs that skip Alembic.

**Apply:**

```bash
cd backend && alembic upgrade head
```

## 2026-08-16 — Neo4j context-graph schema (not Alembic)

Neo4j constraints/indexes are initialized by `ContextGraphStore.initialize_schema()`
(`backend/app/context_graph/schema.py`). There is no Alembic revision for the
graph. Recovery is `python backend/scripts/rebuild_context_graph.py`, which
clears only `ContextNode` labels and reprojects `jira_issue` / `github_issue` /
`github_pr` / issue-keyed `document` chunks from Qdrant plus approved
`IncidentResolution` rows from PostgreSQL.

## Production invariant — descriptive revision IDs

[`backend/alembic/env.py`](../backend/alembic/env.py) creates or widens
`alembic_version.version_num` to `VARCHAR(128)` before migration execution.
Do not remove this: `0003_chat_messages_session_cursor_index` exceeds Alembic's
default 32-character version column.

Production startup runs `init_db()` first for this repository's historical
baseline tables, then `alembic upgrade head` for tracked deltas.

On this Mac, that happens when `./scripts/deploy-prod.sh` reloads `launchd`
(the new release’s backend). Isolated development (`:5433` / `contexto_dev_*`)
is a different database — `alembic upgrade head` there does not migrate
production. App rollback (`scripts/rollback-prod.sh`) does not reverse
Alembic; undo a schema-changing publish with `scripts/restore-prod.sh` from
the backup deploy just wrote. See [`LOCAL_PRODUCTION_DEPLOYMENT.md`](./LOCAL_PRODUCTION_DEPLOYMENT.md).

## 2026-08-14 — Scheduled briefing tables

**Alembic:** [`backend/alembic/versions/0004_briefing_tables.py`](../backend/alembic/versions/0004_briefing_tables.py)

- Creates `user_external_identities`, `briefing_definitions`, and `briefing_runs`.
- Installed daily-instance head is whatever `~/.contexto/prod/current` last
  started (2026-08-14 release was `0004_briefing_tables`). `0005` is in the
  git checkout until `./scripts/deploy-prod.sh` is run.

**Apply:**

```bash
cd backend && alembic upgrade head
```

## 2026-08-14 — Chat message cursor pagination index

**Alembic:** [`backend/alembic/versions/0003_chat_messages_session_cursor_index.py`](../backend/alembic/versions/0003_chat_messages_session_cursor_index.py)

- Adds `ix_chat_messages_session_created_id` on `(session_id, created_at, id)` to support keyset pagination of chat session history.
- The `/api/sessions/{session_id}/messages` cursor endpoint returns chronological pages while scanning newest records first.

**Apply:**

```bash
cd backend && alembic upgrade head
```

## 2026-08-14 — GC1 chat session scope_mode

**Alembic:** [`backend/alembic/versions/0002_chat_session_scope.py`](../backend/alembic/versions/0002_chat_session_scope.py)

- Adds `chat_sessions.scope_mode` (`scoped` | `all_authorized`), default `scoped`, indexed.
- Makes `chat_sessions.tenant_id` nullable on PostgreSQL so generic (all-authorized) sessions can persist without a single workspace.
- Runtime backfill also lives in `_ensure_chat_session_columns()` in [`backend/app/models/db.py`](../backend/app/models/db.py) for local DBs that skip Alembic.

**Constraints (application-enforced):**

- `scope_mode=scoped` → `tenant_id` required
- `scope_mode=all_authorized` → `tenant_id` and `project_id` must be null; sessions are user-owned; cannot resolve into memory

**Apply:**

```bash
cd backend && alembic upgrade head
# or restart backend so init_db() `_ensure_chat_session_columns` runs
```
