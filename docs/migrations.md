# Migrations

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
