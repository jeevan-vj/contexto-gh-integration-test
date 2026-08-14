# Migrations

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
