# Local Production Deployment

## Purpose

Run Contexto as the durable instance on one macOS workstation while keeping application releases independent from PostgreSQL, Qdrant, uploaded documents, configuration, and backups.

This deployment is localhost-only. It does not push code or images to a remote registry.

## Runtime layout

| Component | Runtime | Persistent location |
| --- | --- | --- |
| PostgreSQL | Docker Compose | external volume `contexto_postgres_data` |
| Qdrant | Docker Compose | external volume `contexto_qdrant_data` |
| Redis | Docker Compose | external volume `contexto_redis_data` |
| Neo4j Community | Docker Compose | external volume `contexto_neo4j_data` (rebuildable projection) |
| Backend | macOS `launchd` | immutable release under `~/.contexto/prod/releases/` |
| Celery worker / beat | macOS `launchd` | same immutable backend release |
| Frontend | macOS `launchd` | Next.js standalone bundle in the release |
| Uploaded documents | host filesystem | `~/.contexto/prod/uploads/` |
| Secrets | host filesystem | `~/.contexto/prod/.env` (`0600`) |
| Backups | host filesystem | `~/ContextoBackups/` |

The native application tier is intentional for this workstation: Docker Hub downloads are denied by the corporate Zscaler policy even after installing the root certificate. Cached and explicitly retagged infrastructure images run with `pull_policy: never`.

## First deployment and future releases

From the repository:

```bash
./scripts/deploy-prod.sh
```

The script:

1. Builds an immutable backend runtime and Next.js production bundle.
2. Creates a logical PostgreSQL dump, a Qdrant snapshot, and an uploads archive.
3. On first adoption only, rotates the existing connector credentials and PostgreSQL password.
4. Reuses the existing external Docker volumes.
5. Atomically moves `~/.contexto/prod/current` to the new release.
6. installs/reloads the `launchd` services.
7. verifies service health and data counts across an application restart.

Open the instance at <http://127.0.0.1:3000>.

No commit or push is required. A release includes the current working-tree content, so run tests before publishing.

## Operations

```bash
# Verify health and persistence
./scripts/verify-prod.sh

# Create a timestamped backup
./scripts/backup-prod.sh

# List local releases
ls ~/.contexto/prod/releases

# Switch to a previously built release without replacing data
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
  docker compose -f docker-compose.infra-prod.yml ps
```

## Data invariants

- Never delete the `contexto_*_data` volumes (Postgres, Qdrant, Redis, Neo4j).
- Neo4j is a derived incident graph. After restore, run `backend/scripts/rebuild_context_graph.py` so it cannot retain facts newer than restored Postgres/Qdrant. Bolt is bound to `127.0.0.1:7687`; the browser UI is not published in production.
- To use a cached infra image: `docker tag neo4j:5.26.0-community contexto-local/neo4j:5.26`.
- Never run a volume-removing Compose command against this instance.
- Do not store production uploads inside the Git checkout.
- Back up before every release and before changing embedding provider/model.
- Run Alembic before starting a release. The version table must remain `VARCHAR(128)` because descriptive revision IDs exceed Alembic's 32-character default.
- Keep `APP_ENV=production`, `AUTH_DISABLED=false`, and `MCP_REQUIRE_API_KEY=true`.
- Keep ports bound to `127.0.0.1`. Add TLS and a reverse proxy before allowing LAN access.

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
