# Project Status

Current branch: `main` (local dirty tree)

Current milestone: LOCAL-PROD-1 durable single-Mac production instance

Completion percentage: local production deployment and verification done

---

## Completed (this slice)

- **LOCAL-PROD-1 (2026-08-14):** Durable localhost-only production instance.
  - PostgreSQL/Qdrant/Redis reuse external named volumes through `docker-compose.infra-prod.yml`.
  - Backend, Celery worker/beat, and Next.js standalone frontend run as `launchd` services.
  - Immutable releases: `~/.contexto/prod/releases/<release>` with atomic `current` symlink.
  - Private secrets and uploads: `~/.contexto/prod/.env` and `~/.contexto/prod/uploads`.
  - Backup, publish, verify, rollback, and restore scripts under `scripts/`.
  - Current release: `local-014d0ac-20260814033448`.
  - Runbook: [`docs/LOCAL_PRODUCTION_DEPLOYMENT.md`](docs/LOCAL_PRODUCTION_DEPLOYMENT.md).

---

## Verification (2026-08-14)

**Passed**

- `pytest backend/tests/test_production_deployment_contract.py -q` → 5 passed
- Production Next.js build completed; dashboard first-load JS 169 kB
- Alembic `upgrade head` / `current` → `0004_briefing_tables`
- Authenticated API login → 2 authorized tenants
- Chrome browser login → `/dashboard`, heading “What can I help with?”, 0 material HTTP failures
- Restart persistence check → 12 tenants, 11 users, 751 Qdrant points, 82 uploaded files unchanged
- IDE lints on changed Python files → no errors

**Not run / blocked**

- Full backend/frontend suites
- Containerized app-tier build: Docker registry blobs remain denied by Zscaler policy

---

## Important decisions

- Application releases and project data have separate lifecycles.
- Cached pinned infrastructure images use `pull_policy: never`; native app releases are the supported local path while Zscaler blocks registry blobs.
- Production remains bound to `127.0.0.1`; LAN access requires a separate TLS/reverse-proxy slice.
- Alembic version storage remains `VARCHAR(128)` for descriptive revision IDs.
- Existing connector ciphertext and the PostgreSQL role password were rotated only after a successful backup.

---

## Outstanding tasks

1. Rotate the live provider key still present in the ignored development `.env` if it has not already been revoked.
2. Ask the network team to allow Docker registry blob/CDN URLs if a fully containerized app tier is required.
3. Run the full backend/frontend suites before the next feature release.

---

## Important files

- `docker-compose.infra-prod.yml`
- `docker-compose.prod.yml`
- `scripts/{deploy,build,backup,verify,rollback,restore}-prod.sh`
- `scripts/{install,run}-prod-services.sh`
- `backend/alembic/env.py`
- `backend/scripts/rotate_connector_encryption_key.py`
- `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`

---

## Database changes

- No business-schema addition in this slice.
- `alembic_version.version_num` widened from 32 to 128 characters.
- Production database is at `0004_briefing_tables`.

---

## APIs changed

- None.

---

## Deployment status

- Production URL: `http://127.0.0.1:3000`
- Services: `launchd` application tier + Docker infrastructure
- Backups: `~/ContextoBackups/`
- Rollback: `./scripts/rollback-prod.sh <release>`
- Restore: `./scripts/restore-prod.sh <backup> --yes`

---

## Next recommended prompt

Continue from LOCAL-PROD-1: run the full backend/frontend suites, rotate the ignored development provider credential, then publish the next local release with `./scripts/deploy-prod.sh` and confirm `./scripts/verify-prod.sh` remains green.
