# Project Status

Current branch: `main` (local dirty tree: CG-OPS solidity slice, not yet committed)

Current milestone: Live Neo4j context graph proven and enabled on the daily instance

Completion percentage: isolated eval + daily env flip + rebuild + `/health/ready` done

---

## Completed (this slice)

- Live Neo4j tests on Bolt `:7688` (4 passed): merge/isolation, status close, close-on-delete, GitHub PR + code.
- Live A/B `--live-neo4j`: `neo4j_live: true`, prior resolution + PR + code, recall_gain 3. [`docs/eval/context-graph-ab-last-run.json`](docs/eval/context-graph-ab-last-run.json).
- `/health` + `/health/live` stay liveness. `/health/ready` probes Neo4j directly when the flag is on.
- Rebuild hydrates `source_code` citations from Qdrant IDs. `source_code` is not in `SUPPORTED_SOURCE_TYPES`.
- Restore fail-closed when the flag is on. `verify-prod.sh` checks `/health/ready` when the flag is on.
- Daily release `local-235b2cd-20260826003701` published. `RAG_CONTEXT_GRAPH_ENABLED=true` in `~/.contexto/prod/.env`. Rebuild projected **26** Qdrant incident sources onto Bolt `:7687`.

---

## Verification (2026-08-26)

**Passed**

- Focused unit tests → **34 passed**
- `pytest tests/test_neo4j_integration.py -m neo4j` on `:7688` → **4 passed**
- Isolated `GET http://127.0.0.1:8100/health/ready` → 200
- `./scripts/deploy-prod.sh` → `[deploy][ok]`
- Daily rebuild → `qdrant_sources=26`, `resolutions=0`
- Daily `GET http://127.0.0.1:8000/health/ready` → 200
- `./scripts/verify-prod.sh` (flag on) → `[verify][ok]` including context graph readiness
- Daily ShopMax chat SSE includes `context_graph_*` fields (not degraded)

**Skipped / expected false**

- Isolated chat `context_graph_used`: isolated Postgres has no ShopMax user; isolated Qdrant was empty.
- Daily ShopMax tenant 3 chat: `context_graph_used=false` because rebuild found issue-keyed sources on tenants 1/5/12, not tenant 3. No `IncidentResolution` rows on daily Postgres.

---

## Important decisions

- Code default and first-create prod env stay `false`. Daily enable is an env flip after eval.
- `/health/ready` must not use `get_context_graph_store()` (null store fail-softs to ok).
- Rollback: set `RAG_CONTEXT_GRAPH_ENABLED=false` in `~/.contexto/prod/.env` and restart backend.

---

## Outstanding tasks

1. Commit this CG-OPS slice when asked (`/commit-slice`).
2. Sync/approve resolutions into ShopMax tenant 3 if you want `context_graph_used=true` on daily chat.
3. MEM-3 SoR write-back remains backlog.

---

## Important files

- `backend/app/main.py`
- `backend/app/context_graph/rebuild.py`
- `backend/app/context_graph/ab_eval.py`
- `scripts/restore-prod.sh`
- `scripts/verify-prod.sh`
- `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`
- `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`

---

## Database changes

- None new. Daily Alembic now matches checkout head `0005_incident_resolution_session`. Neo4j rebuilt from Qdrant (26 sources).

---

## Next recommended prompt

Daily graph is on at http://127.0.0.1:3000 / :8000 (`/health/ready` green, 26 projected sources). Isolated checkout remains :3100/:8100 / Bolt :7688. Commit the CG-OPS slice when ready. To see context_graph_used in ShopMax chat, ingest or approve a SHOP-* resolution into tenant 3.
