# ADR-0003: Microsoft Graph connectors and incremental sync

Status

Accepted

Date

2026-08-06

## Context

Contexto needs Microsoft 365 ingestion (SharePoint, Teams, OneNote) with reliable incremental updates and tenant-safe connector operations. SharePoint existed with deployment-wide Graph credentials and delete-before-upsert vector writes.

## Problem

- Global `SHAREPOINT_*` env credentials do not scale for multi-tenant connector instances.
- Connector write endpoints lacked curator/admin RBAC parity with ingestion.
- Overlapping sync jobs could race cursors and vector state.
- Vector upserts used random point IDs and delete-before-upsert, leaving retrieval gaps during updates.

## Decision

1. **Per-instance Graph credentials** stored encrypted on `ConnectorInstance` (`auth_data_encrypted` + optional `config.graph_auth`), with deployment env vars as documented fallback only.
2. **Project-scoped authorization** — indexed Microsoft content is readable by authorized Contexto project members; Microsoft item-level ACL trimming is deferred and disclosed at setup.
3. **Polling/delta first** — Graph delta (SharePoint drives) and checkpoint polling (Teams, OneNote) are correctness mechanisms; notifications only reduce latency when enabled.
4. **Cursor advancement** only after successful indexing for a scope; partial drive failures do not advance that drive's delta link.
5. **Versioned vector replacement** with stable chunk point IDs and `source_revision` cleanup replaces delete-before-upsert as the default indexing path.
6. **Optional CocoIndex pilot** behind `COCOINDEX_PILOT_ENABLED`; production adoption requires passing freshness, isolation, hybrid retrieval, and failure-recovery gates.
7. **Alembic** is the migration path for new schema (starting with `tenants.index_fingerprint`).

## Alternatives Considered

1. Keep deployment-wide SharePoint credentials only — rejected for multi-tenant product boundary.
2. Enforce Microsoft item ACLs at retrieval in v1 — deferred (complex, inconsistent with project-scope model).
3. CocoIndex as mandatory indexer on day one — rejected; gated pilot with versioned upsert fallback.
4. Webhook-only Teams/OneNote sync — rejected; polling/checkpoints remain source of truth.

## Trade-offs

Advantages

- Clear tenant/instance credential boundary.
- Safer concurrent sync and vector activation.
- Stable chunk IDs improve incremental correctness.

Disadvantages

- Two indexing paths during CocoIndex pilot evaluation.
- Teams/OneNote lack SharePoint-grade delta; polling cost remains.

## Consequences

- New Microsoft connectors must use `app/connectors/graph/*` and `ConnectorSyncItem` ledger.
- Connector mutations require curator/admin (`INGEST_MINIMUM_ROLE`).
- Future schema changes use Alembic, not new `_ensure_*` patches.
- **CocoIndex pilot (2026-08-13 harden):** when `COCOINDEX_PILOT_ENABLED=true`, `index_canonical_record` dual-writes production (versioned upsert → main collection) plus an isolated shadow collection (`COCOINDEX_PILOT_COLLECTION`). It is not an import-only stub. `COCOINDEX_PILOT_STRICT` fails the sync scope on shadow errors; non-strict logs and continues. Production query routing stays on the main collection until [`docs/indexing/COCOINDEX_PILOT_GONOGO.md`](../indexing/COCOINDEX_PILOT_GONOGO.md) records a signed GO. Full CocoIndex ETL/Postgres state store is out of scope until a superseding ADR.

## Related Files

- `backend/app/connectors/graph/`
- `backend/app/connectors/syncers/sharepoint.py`
- `backend/app/connectors/syncers/teams.py`
- `backend/app/connectors/syncers/onenote.py`
- `backend/app/connectors/sync_lock.py`
- `backend/app/indexing/versioned_upsert.py`
- `backend/app/indexing/cocoindex_pilot.py`
- `docs/M365_INCREMENTAL_SYNC_SPEC.md`

## References

Documentation

- Microsoft Graph delta query
- ADR-0001 system boundary
