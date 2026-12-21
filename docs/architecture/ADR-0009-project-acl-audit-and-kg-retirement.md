# ADR-0009: Project ACLs, append-only audit, and Postgres KG retirement

Status

Accepted

Date

2026-12-21

## Context

Tenant membership was the only access check. A developer in Tenant 1 could read every project in that tenant, including through Qdrant and the Neo4j context graph. There was no append-only record of who queried, synced, approved, or wrote externally. Signed Jira webhooks were accepted and then discarded by `JiraSyncer.sync_incremental`. A separate Postgres LLM knowledge graph (`backend/app/kg/`, `RAG_KG_ENABLED`) still sat beside the Neo4j incident projection.

## Problem

Phase 0 needs a foundation for trust and isolation before later retrieval work: project-scoped reads, an audit trail that cannot be edited through the API, webhook indexing that matches the poll identity, and one graph implementation.

## Decision

1. **`project_members` is an explicit allow-list.** A non-admin with one or more rows in a tenant can list, read, and query only those projects. Tenant admins stay unrestricted, which preserves current admin behavior with no membership rows. A non-admin with zero rows also stays tenant-wide, so existing installs do not lose access until an admin assigns a project. Assigning Project A then removes Project B. API reads of a forbidden project return 403. Qdrant filters take `project_ids`, and Neo4j `_visible()` adds `$allowed_project_ids`.

2. **`audit_log` is append-only.** The writer records `actor_id`, `initiator_kind` (`person` or `automation`), `action`, `tenant_id`, `project_id`, `resource_type`, `resource_id`, `metadata`, and naive UTC `created_at`. SQLAlchemy listeners and database triggers reject updates and deletes. `GET /api/audit` is admin-only. PUT, PATCH, and DELETE are not registered, so they return 405. Chat queries, connector syncs, webhooks, automation triggers, incident approvals, and Jira comment writes call the writer.

3. **Jira webhooks index immediately and leave the poll cursor alone.** `jira:issue_created` and `jira:issue_updated` build the same document as the native poll and upsert it. A `connector_sync_items` row records the hash. The scoped poll cursor is not moved, so a later poll still fetches issues the webhook skipped and re-upserts the same source name.

4. **The Postgres LLM KG is retired.** `backend/app/kg/`, `rag_kg_enabled`, the KG settings, the test extraction endpoint, the Celery task, and the `kg_*` tables are removed. `rag_context_graph_enabled` and `backend/app/context_graph/` stay.

## Alternatives Considered

- Require a membership row for every non-admin immediately, with a migration that copies every current project to every member. Rejected because assigning one project later would be the only way to restrict someone, and a backfill would hide that the default is still open. The zero-row legacy path makes the restriction explicit.
- Advance the Jira poll cursor to the webhook issue timestamp. Rejected because that skips issues updated between the old cursor and the webhook.
- Keep `RAG_KG_ENABLED` as a dead flag. Rejected because a flag that no longer changes behavior is a trap for operators.

## Trade-offs

Advantages

- Project B is absent from the API, the vector filter, and the graph predicate once a membership exists.
- Audit rows survive a later attempt to edit them in the same session.
- Webhook and poll share a source identity without a network call on the webhook path.

Disadvantages

- A non-admin with no rows can still read every project. That is the compatibility rule and it is tested.
- Webhook bodies that omit comments are refreshed on the next poll. The cursor is intentionally left behind so that refresh happens.
- Downgrading Alembic `0011` recreates empty KG tables. It does not restore extracted rows.

## Consequences

Future project features should call `allowed_project_ids` / `enforce_project_access` instead of trusting tenant membership alone. New external writes should call `write_audit_log`. Do not reintroduce a second knowledge graph beside `context_graph`.

## Related Files

- `backend/app/models/db.py`
- `backend/app/security/rbac.py`
- `backend/app/security/query_scope.py`
- `backend/app/security/audit.py`
- `backend/app/api/tenants.py`
- `backend/app/api/audit.py`
- `backend/app/vectordb/search.py`
- `backend/app/context_graph/schema.py`
- `backend/app/connectors/syncers/jira.py`
- `backend/alembic/versions/0011_project_acl_audit_drop_kg.py`

## References

- [ADR-0004](ADR-0004-context-graph-projection.md)
- [docs/migrations.md](../migrations.md)
- [docs/API.md](../API.md)
