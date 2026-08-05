# Project Status

Current branch: `main`
Current milestone: CLI-first local developer workflow
Completion percentage: 100% for this slice

---

## Completed

- Added `backend/scripts/start_backend_local.sh` utility script to configure and start backend quickly.
- Script supports:
  - `--with-infra` to start `postgres/qdrant/redis` from `docker-compose.dev.yml`
  - `--install` to create/install backend virtualenv dependencies
  - `--auth-disabled` for quick local auth-off boot
  - `--print-only` for resolved runtime preview
- Updated docs references in:
  - `AGENTS.md`
  - `docs/CLI.md`
  - `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md` changelog
- Added Cursor slash command:
  - `.cursor/commands/bootstrap-backend.md`

---

## Current State

Current architecture: unchanged
Current implementation: backend startup utility added, no API contract changes
Current environment: local script assumes host-level backend + optional dockerized infra

---

## Outstanding Tasks

- Optional: add shellcheck/lint automation for `*.sh` scripts.
- Optional: add matching Windows/PowerShell startup helper.
- Optional: include `.env` template generator for first-time setup.

---

## Important Decisions

- Keep utility as a standalone script under `backend/scripts/` instead of extending `start-dev.sh`, so backend-only startup remains lightweight.
- Preserve existing manual startup commands and add script as an additive path.

---

## Current Risks

- If local `.env` values point to container hostnames (`postgres`, `qdrant`) while running backend on host, startup can fail without `--with-infra` + host-resolvable settings.
- Script assumes Python 3 and `docker-compose` are installed when optional flags are used.

---

## Important Files

- `backend/scripts/start_backend_local.sh`
- `.cursor/commands/bootstrap-backend.md`
- `AGENTS.md`
- `docs/CLI.md`
- `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`

---

## Database Changes

None.

---

## APIs Changed

None.

---

## Testing Status

Passing:
- `bash backend/scripts/start_backend_local.sh --help`
- `bash backend/scripts/start_backend_local.sh --print-only --auth-disabled`

Not tested in this slice:
- full end-to-end backend runtime with `--with-infra` in this exact run

---

## Deployment Status

Development only. No deployment changes.

---

## Next Recommended Prompt

“Run `bash backend/scripts/start_backend_local.sh --with-infra --install` and smoke-test `contexto doctor` + `contexto ask` against localhost, then refine script output/error messages if needed.”
