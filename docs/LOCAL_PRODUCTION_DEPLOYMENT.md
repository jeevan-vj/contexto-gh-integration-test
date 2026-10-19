# Local Production Deployment

Canonical operator guide for the **daily instance** on this Mac and how to **promote a stable git-checkout feature** into it.

This deployment is localhost-only. It does not push code or images to a remote registry.

Roadmap item: `LOCAL-PROD-1` in [`RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`](./RAG_AND_JAN_IMPROVEMENT_ROADMAP.md). Isolation issue: [`engineering/issues.md`](./engineering/issues.md) (2026-08-25).

---

## What we run (and why it is not “all containers”)

| Tier | How it runs | Why |
| --- | --- | --- |
| PostgreSQL, Qdrant, Redis, Neo4j | Docker Compose [`docker-compose.infra-prod.yml`](../docker-compose.infra-prod.yml) | Persistent data in **external** volumes `contexto_*_data`. Images are cached `contexto-local/*` with `pull_policy: never`. |
| Backend, Celery worker/beat, frontend | macOS `launchd` (`com.contexto.*`) | Docker Hub blob pulls are denied by Zscaler, so we cannot build/pull `python` / `node` app images reliably. Releases are native copies under `~/.contexto/prod/`. |

[`docker-compose.prod.yml`](../docker-compose.prod.yml) is the **full-stack contract** (immutable images, localhost binds, external volumes). This workstation’s live path is **infra Compose + `./scripts/deploy-prod.sh`**.

Do not use root [`docker-compose.yml`](../docker-compose.yml) or [`docker-compose.dev.yml`](../docker-compose.dev.yml) against the daily data volumes.

---

## Two runtimes on one Mac

Keep day-to-day usage on the adopted production instance. Develop in the git checkout against a **separate** Compose project so they never share ports or volumes.

| Surface | Daily production (use this) | Isolated development (code here) |
| --- | --- | --- |
| UI | <http://127.0.0.1:3000> | <http://127.0.0.1:3100> |
| API | <http://127.0.0.1:8000> | <http://127.0.0.1:8100> |
| PostgreSQL | `127.0.0.1:5432` / `contexto_postgres_data` | `127.0.0.1:5433` / `contexto_dev_postgres_data` |
| Qdrant | `127.0.0.1:6333` / `contexto_qdrant_data` | `127.0.0.1:6334` / `contexto_dev_qdrant_data` |
| Redis | `127.0.0.1:6379` / `contexto_redis_data` | `127.0.0.1:6380` / `contexto_dev_redis_data` |
| Neo4j Bolt | `127.0.0.1:7687` / `contexto_neo4j_data` | `127.0.0.1:7688` / `contexto_dev_neo4j_data` |
| App process | `launchd` from `~/.contexto/prod/current` | git checkout (`./start-dev.sh`) |
| Secrets | `~/.contexto/prod/.env` (`0600`) | checkout `.env` / `backend/.env` (overridden for infra URLs) |
| Uploads | `~/.contexto/prod/uploads/` | checkout `backend/uploads/` (do not use for prod) |

`start-dev.sh` and `backend/scripts/start_backend_local.sh` **always override** `DATABASE_URL`, `QDRANT_URL`, Redis, and Neo4j to the isolated ports **after** sourcing `.env`. A leftover `:5432` in the checkout env cannot write production data.

---

## Daily instance layout

| Component | Persistent location |
| --- | --- |
| PostgreSQL / Qdrant / Redis / Neo4j | Docker volumes `contexto_postgres_data`, `contexto_qdrant_data`, `contexto_redis_data`, `contexto_neo4j_data` |
| Immutable app releases | `~/.contexto/prod/releases/<release>/` |
| Live symlink | `~/.contexto/prod/current` → one release |
| Current release name | `~/.contexto/prod/release` |
| Uploads | `~/.contexto/prod/uploads/` |
| Secrets | `~/.contexto/prod/.env` |
| Backups | `~/ContextoBackups/` |
| launchd | `~/Library/LaunchAgents/com.contexto.{backend,celery-worker,celery-beat,frontend}.plist` |
| Logs | `~/.contexto/prod/logs/` |

This Mac is **already adopted** (`~/.contexto/prod/.adopted`). First-run credential rotation and volume takeover already happened on 2026-08-14. Do not delete `.adopted` or the `contexto_*_data` volumes.

### Confirm it is up

```bash
curl -fsS http://127.0.0.1:8000/health
# {"status":"ok"}

open http://127.0.0.1:3000

CONTEXTO_PROD_ENV_FILE="$HOME/.contexto/prod/.env" \
  docker compose --env-file "$HOME/.contexto/prod/.env" \
  -f docker-compose.infra-prod.yml ps

launchctl print "gui/$(id -u)/com.contexto.backend" | head
cat ~/.contexto/prod/release
```

---

## Isolated development (unstable work)

```bash
./start-dev.sh
```

Or separately:

```bash
bash backend/scripts/start_backend_local.sh --with-infra --install
cd frontend && npm run dev   # :3100 → API http://127.0.0.1:8100
```

Scratch schema lives only in `contexto_dev_*`. Isolated `alembic upgrade head` does **not** migrate production Postgres.

Stop checkout processes with Ctrl+C in `./start-dev.sh`. That leaves `contexto-dev` containers running. To stop them (volumes stay):

```bash
docker compose -f docker-compose.dev.yml down
```

Never `down -v` against either project.

---

## Promote a stable feature to the daily instance

Publish **replaces the app release**. It does **not** copy `contexto_dev_*` data into production. Production memory (tickets, chats, Qdrant chunks, uploads) stays on `contexto_*_data`.

A release is the **working tree on disk**, not `git HEAD`. Uncommitted files are included. Stash or revert unrelated dirty files first.

### 1. Gate: the slice is actually stable

- Feature works on <http://127.0.0.1:3100> against isolated infra.
- Focused tests pass (`pytest` / `vitest` for the slice). If you touched deploy scripts, also `pytest backend/tests/test_production_deployment_contract.py`.
- Schema/API/docs updated in the same tree ([`migrations.md`](./migrations.md) if Alembic changed).
- `git status` shows only the files you intend to ship.

### 2. Confirm daily instance is healthy before cutover

```bash
curl -fsS http://127.0.0.1:8000/health
ls ~/.contexto/prod/releases
cat ~/.contexto/prod/release    # remember this name for rollback
```

### 3. Publish

```bash
./scripts/deploy-prod.sh
```

That script:

1. Builds a new immutable backend copy + Next.js standalone bundle into `~/.contexto/prod/releases/local-<git>-<timestamp>/`.
2. Backs up production PostgreSQL, Qdrant, and uploads to `~/ContextoBackups/<timestamp>/`.
3. Leaves `contexto-dev` running (does not `docker compose … docker-compose.dev.yml down`).
4. Points `~/.contexto/prod/current` at the new release.
5. Reloads `launchd` (`com.contexto.*`). Backend start runs `init_db()` then `alembic upgrade head` **against production Postgres**.
6. Runs [`scripts/verify-prod.sh`](../scripts/verify-prod.sh) (health + counts across an app restart).

Open <http://127.0.0.1:3000> and exercise the new feature. Isolated :3100 is unchanged.

Optional extra check:

```bash
./scripts/verify-prod.sh
```

### 4. If the new release is bad

**App-only rollback** (data volumes unchanged). Safe when the failed release did **not** apply a new Alembic revision:

```bash
ls ~/.contexto/prod/releases
./scripts/rollback-prod.sh <previous-release-name>
```

**Schema-changing release:** backend start already ran `alembic upgrade head` on production Postgres. Switching the app symlink back does **not** undo migrations. Restore the backup that `deploy-prod.sh` just wrote:

```bash
ls ~/ContextoBackups
./scripts/restore-prod.sh ~/ContextoBackups/<timestamp> --yes
```

If `RAG_CONTEXT_GRAPH_ENABLED=true` in the prod env, restore runs `rebuild_context_graph.py` and **fails** if rebuild fails. If the flag is off, restore skips the rebuild.

---

## First adoption (already done on this Mac)

Only if `~/.contexto/prod/.adopted` is missing. `./scripts/deploy-prod.sh` then:

1. Creates `~/.contexto/prod/.env` (production JWT, Postgres password, Fernet key).
2. Requires an existing Postgres container on `contexto_postgres_data`.
3. Rotates connector ciphertext to the new Fernet key and the Postgres role password.
4. Copies `backend/uploads/` into `~/.contexto/prod/uploads/` once.
5. Takes over ports 3000/8000 for `launchd`.

Do not re-run adoption. Do not point a new `.env` at the known development Fernet key.

---

## Operations

```bash
# Health + persistence (restarts launchd app processes briefly)
./scripts/verify-prod.sh

# Extra timestamped backup (deploy already backs up)
./scripts/backup-prod.sh

# List releases
ls ~/.contexto/prod/releases
cat ~/.contexto/prod/release

# App rollback (see schema warning above)
./scripts/rollback-prod.sh <release-name>

# Restore a data backup (destructive; creates a safety backup first)
./scripts/restore-prod.sh ~/ContextoBackups/<timestamp> --yes
```

Logs:

```bash
tail -f ~/.contexto/prod/logs/backend.log
tail -f ~/.contexto/prod/logs/backend.error.log
tail -f ~/.contexto/prod/logs/frontend.error.log
```

Infrastructure:

```bash
CONTEXTO_PROD_ENV_FILE="$HOME/.contexto/prod/.env" \
  docker compose --env-file "$HOME/.contexto/prod/.env" \
  -f docker-compose.infra-prod.yml ps
```

---

## Data invariants

- Never delete `contexto_*_data` (Postgres, Qdrant, Redis, Neo4j) or `contexto_dev_*`.
- Never `docker compose down -v` against either project.
- Isolated development uses `contexto_dev_*` and ports 5433/6334/6380/7688/8100/3100. Never point the checkout at production `:5432` / `:6333`.
- `./scripts/deploy-prod.sh` must not stop `docker-compose.dev.yml`. Publish replaces only `~/.contexto/prod/current` and `launchd`.
- Neo4j is a rebuildable projection. Isolated Bolt is `127.0.0.1:7688` (browser `127.0.0.1:7475`). Production Bolt is `127.0.0.1:7687`; the browser UI is not published.
- Pin the cached image as `contexto-local/neo4j:5.26`. If Docker Hub blobs are blocked, pull `public.ecr.aws/docker/library/neo4j:5.26.0-community` and retag. `start-dev.sh` and `deploy-prod.sh` do this automatically.
- Isolated checkout may enable `RAG_CONTEXT_GRAPH_ENABLED=true` against `:7688`. Code default and first-create prod env stay `false`.
- `GET /health` remains liveness. `GET /health/ready` fails closed on Postgres, Qdrant, Redis (Celery on), insecure production config, and Neo4j when the graph flag is on. `./scripts/verify-prod.sh` requires `/health/ready`.

### Enable the daily context graph after eval

Only after isolated live A/B (`neo4j_live: true`, prior resolution recalled) and the working tree is this slice:

1. `./scripts/backup-prod.sh`
2. `./scripts/deploy-prod.sh` (does **not** flip the flag)
3. Set `RAG_CONTEXT_GRAPH_ENABLED=true` in `~/.contexto/prod/.env` (Bolt stays `127.0.0.1:7687`)
4. Restart `com.contexto.backend` and `com.contexto.celery-worker`
5. `cd ~/.contexto/prod/current/backend && .venv/bin/python scripts/rebuild_context_graph.py`
6. `./scripts/verify-prod.sh` and `curl -fsS http://127.0.0.1:8000/health/ready`

Rollback: set the flag back to `false` and restart backend. Vectors are unchanged; Neo4j is rebuildable.

If daily Qdrant has no issue-keyed sources, `/health/ready` and rebuild success are the gate. `context_graph_used` stays false until Jira/GitHub/approved resolutions exist.
- Do not store production uploads inside the Git checkout.
- Back up before every release and before changing embedding provider/model.
- Alembic `alembic_version.version_num` must remain `VARCHAR(128)`.
- Keep `APP_ENV=production`, `AUTH_DISABLED=false`, and `MCP_REQUIRE_API_KEY=true` in `~/.contexto/prod/.env`.
- Keep ports bound to `127.0.0.1`. Add TLS and a reverse proxy before allowing LAN access.

---

## 2026-08-14 implementation record

Impacted components: `docker-compose.infra-prod.yml`, `docker-compose.prod.yml`, `scripts/*-prod.sh`, `backend/alembic/env.py`, and macOS launch agents.

Problems encountered:

- Zscaler trusted the Docker certificate after remediation but continued to deny registry blob downloads by policy.
- The existing connector credentials used a key from `backend/.env`, not the documented development fallback.
- Alembic could not store `0003_chat_messages_session_cursor_index` in its default `VARCHAR(32)` version column.
- Orphan development servers retained ports 8000 and 3000 during the first service handover.

Solutions:

- Use cached pinned infrastructure images and immutable native app releases until registry policy permits image pulls.
- Rotate connector ciphertext transactionally after a successful backup.
- Pre-create/widen `alembic_version.version_num` to `VARCHAR(128)`.
- Unload old services and verify port ownership before starting production launch agents.

## 2026-08-16 — Neo4j incident context graph

Impacted components: `docker-compose*.yml`, `backend/app/context_graph/`, `scripts/{deploy,verify,restore}-prod.sh`.

Decision: Neo4j Community is a rebuildable projection beside Postgres and Qdrant. Production Bolt binds `127.0.0.1:7687`; browser UI stays development-only. Restore rebuilds Contexto-managed labels from canonical stores.

## 2026-08-25 — isolate development from the daily instance

Impacted components: `docker-compose.dev.yml`, `scripts/dev-common.sh`, `start-dev.sh`, `backend/scripts/start_backend_local.sh`, `scripts/deploy-prod.sh`, `scripts/verify-prod.sh`, `frontend/package.json`.

Problem: `docker-compose.dev.yml` used the same host ports and Compose volume names as production (`contexto_postgres_data`, `:5432`, `:3000`, `:8000`). `deploy-prod.sh` also ran `docker compose -f docker-compose.dev.yml down` on every publish.

Solution: project `contexto-dev` with explicit `contexto_dev_*` volumes and offset ports. Start scripts override infra URLs after sourcing `.env`. Publish leaves isolated infra running. `verify-prod.sh` checks Alembic against the installed release head instead of pinning `0004_briefing_tables`.

## 2026-08-25 — operator guide for promote-when-stable

Impacted: this file, `AGENTS.md`, `HANDOFF.md`.

Decision: one canonical promote path — stable on `:3100` / `contexto_dev_*`, then `./scripts/deploy-prod.sh` (working tree → `~/.contexto/prod/current`). App rollback does not undo Alembic; schema-changing publishes need `restore-prod.sh` from the backup that deploy just created.

## 2026-08-25 — Neo4j Community runtime

Impacted: `docker-compose.dev.yml`, `docker-compose.infra-prod.yml`, `docker-compose.prod.yml`, `scripts/dev-common.sh`, `scripts/prod-common.sh`, `scripts/deploy-prod.sh`.

Problem: Compose declared Neo4j but start/deploy never pinned or started it. No image, no volume, no container. Checkout used `CONTEXT_GRAPH_STORE=memory`. Passing the app env file into the Neo4j container mapped `NEO4J_DATABASE` onto `neo4j.conf` and crashed Community 5.26 (`Unrecognized setting: DATABASE`).

Solution: pin `contexto-local/neo4j:5.26` from `neo4j:5.26.0-community` or `public.ecr.aws/docker/library/neo4j:5.26.0-community`. Isolated start waits on `:7688` / browser `:7475`. Daily infra Bolt `:7687` with no published browser. `NEO4J_AUTH` is required in prod env. Neo4j service receives only `NEO4J_AUTH` + heap, not `env_file`. First-create prod env still writes `RAG_CONTEXT_GRAPH_ENABLED=false`; enable after eval via the operator steps above.

## 2026-08-26 — live Neo4j eval and ops contracts

Impacted: `backend/app/main.py`, `backend/app/context_graph/rebuild.py`, `backend/app/context_graph/ab_eval.py`, `scripts/restore-prod.sh`, `scripts/verify-prod.sh`.

Decision: `/health` stays liveness. `/health/ready` (CG-OPS) failed only when the graph flag was on and Neo4j was down. STAB-007 (2026-09-02) expanded the same endpoint to also fail closed on Postgres, Qdrant, Redis, and insecure production config; Neo4j remains flag-gated. Restore rebuild is required when the flag is on. Rebuild hydrates `source_code` evidence from Qdrant point IDs without adding `source_code` to `SUPPORTED_SOURCE_TYPES`. Live A/B uses `--live-neo4j`. Daily enable is an env flip after eval, not a code-default change.

## 2026-09-02 — STAB-007 readiness probes

Impacted: `backend/app/health/ready.py`, `backend/app/main.py`, `backend/tests/test_health.py`.

Problem: `/health/ready` only probed Neo4j, so a deploy could look ready with Postgres/Qdrant/Redis down, or with `JWT_SECRET_KEY=change_me` / `AUTH_DISABLED=true` in production.

Solution: structured checks for config, postgres, qdrant, redis (skip if `USE_CELERY=false`), optional chat LLM (reported, not blocking), and existing context-graph probe. Credential URLs and placeholder secret values are stripped from the payload. Chat still fail-softs if Neo4j is down.

Constraint: do not treat `get_context_graph_store()` as a readiness probe; it fail-softs to null. Do not 503 ready on LLM failure.

