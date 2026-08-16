# Migrations

## 2026-08-16 — Neo4j context-graph schema (not Alembic)

Neo4j constraints/indexes are initialized by `ContextGraphStore.initialize_schema()`
(`backend/app/context_graph/schema.py`). There is no Alembic revision for the
graph. Recovery is `python backend/scripts/rebuild_context_graph.py`, which
clears only `ContextNode` labels and reprojects `jira_issue` chunks from Qdrant
plus approved `IncidentResolution` rows from PostgreSQL.

## Production invariant — descriptive revision IDs

[`backend/alembic/env.py`](../backend/alembic/env.py) creates or widens
`alembic_version.version_num` to `VARCHAR(128)` before migration execution.
Do not remove this: `0003_chat_messages_session_cursor_index` exceeds Alembic's
default 32-character version column.

Production startup runs `init_db()` first for this repository's historical
baseline tables, then `alembic upgrade head` for tracked deltas.

## 2026-08-14 — Scheduled briefing tables

**Alembic:** [`backend/alembic/versions/0004_briefing_tables.py`](../backend/alembic/versions/0004_briefing_tables.py)

- Creates `user_external_identities`, `briefing_definitions`, and `briefing_runs`.
- Current production head: `0004_briefing_tables`.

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
