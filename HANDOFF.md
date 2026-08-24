# Project Status

Current branch: `main` (local dirty tree)

Current milestone: Isolated daily-prod + checkout development runtimes; Neo4j Community actually running

Completion percentage: dual-environment isolation implemented; Neo4j projection store is up on both runtimes; dirty MEM/CG app work is **not** published to the daily instance

---

## Completed (this slice)

- Neo4j Community 5.26 is pinned as `contexto-local/neo4j:5.26` (sourced from `neo4j:5.26.0-community` / `public.ecr.aws/docker/library/neo4j:5.26.0-community`).
- Isolated `start_dev_infra` now starts Postgres/Qdrant/Redis/**Neo4j** and waits for Bolt `:7688` (browser `:7475`).
- Daily infra Neo4j is healthy on `127.0.0.1:7687` / `contexto_neo4j_data`. Browser UI is not published. `RAG_CONTEXT_GRAPH_ENABLED=false` in prod env.
- Neo4j Compose service no longer mounts the app env file (`NEO4J_DATABASE` was mapped onto `neo4j.conf` and crashed the container).
- Checkout `.env` uses `CONTEXT_GRAPH_STORE=neo4j` (was `memory`). `start-dev.sh` still overrides `NEO4J_URI` to `:7688`.

---

## Verification (2026-08-25)

**Passed**

- `pytest backend/tests/test_production_deployment_contract.py -v` → **13 passed**
- `NEO4J_URI=bolt://127.0.0.1:7688 pytest backend/tests/test_neo4j_integration.py -m neo4j -v` → **1 passed**
- Isolated `contexto-dev-neo4j-1` healthy: Bolt `:7688`, browser `:7475`
- Daily `contexto-infra-prod-neo4j-1` healthy: Bolt `:7687` only
- Daily API still `GET http://127.0.0.1:8000/health` → `{"status":"ok"}`

**Not run / blocked**

- `./scripts/deploy-prod.sh` was **not** run. The working tree still has unpublished MEM-1/2 + CG-2..5 changes; publishing would replace the daily instance.
- `./scripts/verify-prod.sh` was **not** run (it restarts launchd app services).
- `./start-dev.sh` app processes (uvicorn/next) were not left running; infra including Neo4j is up.
- Daily chat still uses vector-only retrieval because the production graph flag is off (ADR-0004).

---

## Important decisions

- Daily instance stays at http://127.0.0.1:3000. Checkout development is http://127.0.0.1:3100.
- Do not share `contexto_*_data` with development. Scratch data lives in `contexto_dev_*`.
- Neo4j is a rebuildable projection. Production stays `RAG_CONTEXT_GRAPH_ENABLED=false` until eval. Isolated checkout may enable the flag against `:7688`.
- Never pass the Contexto app env file into the Neo4j container.
- If Docker Hub blobs are denied, pull Neo4j from `public.ecr.aws/docker/library/neo4j:5.26.0-community` and retag.

---

## Outstanding tasks

1. From this checkout: `./start-dev.sh` to run isolated apps against `:8100` / `:3100` (infra including Neo4j is already up).
2. When a checkout feature is stable on `:3100`: follow **Promote a stable feature** in [`docs/LOCAL_PRODUCTION_DEPLOYMENT.md`](docs/LOCAL_PRODUCTION_DEPLOYMENT.md), then `./scripts/deploy-prod.sh`.
3. MEM-3 SoR write-back remains backlog.
4. Enable `RAG_CONTEXT_GRAPH_ENABLED` on the daily instance only after eval.

---

## Important files

- `docker-compose.dev.yml`
- `docker-compose.infra-prod.yml`
- `scripts/dev-common.sh`
- `scripts/prod-common.sh`
- `scripts/deploy-prod.sh`
- `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`
- `docs/engineering/issues.md`

---

## Database changes

- None published. Alembic `0005_incident_resolution_session` is in the working tree; the installed production release is still whatever `~/.contexto/prod/current` last deployed.
- Neo4j volumes created: `contexto_neo4j_data` (daily) and `contexto_dev_neo4j_data` (isolated). Schema is initialized by `ContextGraphStore.initialize_schema()`, not Alembic.

---

## Next recommended prompt

Daily instance is http://127.0.0.1:3000 (launchd + docker-compose.infra-prod.yml, Neo4j Bolt :7687 with graph flag off). Isolated development is :3100/:8100, contexto_dev_* volumes, Neo4j Bolt :7688 / browser :7475. Operator promote/rollback: docs/LOCAL_PRODUCTION_DEPLOYMENT.md. Continue developing in the git checkout; only run ./scripts/deploy-prod.sh when a slice is stable on :3100 and git status is only the files you intend to ship.
