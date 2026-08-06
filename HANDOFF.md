# Project Status

Current branch: `main`

Current milestone: Agent productivity optimization foundation (workflow activation + repository memory)

Completion percentage: 85% (core stability and CLI v0.1 shipped; workflow activation slice in progress)

---

## Completed

- Core platform milestones shipped and logged in `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md` (agent modes, connectors hardening, OIDC, CLI v0.1).
- Local health endpoint and dashboard integration completed.
- CLI v0.1 delivered as a thin client over existing backend APIs.

---

## Current State

Current architecture:
- Multi-tenant FastAPI + Qdrant + Next.js with LangGraph RAG.
- Systems-of-record boundary enforced: Contexto augments Jira/Confluence/GitHub/Slack/Cursor instead of replacing them.

Current implementation:
- Stable RAG + streaming contract with mode-aware outputs.
- Connector security hardening (signed OAuth state and fail-closed webhook verification) is in place.
- Documentation/rule framework is broad, but operational handoff and ADR memory scaffolding are still being tightened.

Current environment:
- Local-first workflow (`backend/scripts/start_backend_local.sh`, `GET /api/local/health`, `contexto doctor`).
- CI covers backend/frontend test jobs; additional smoke automation is planned.

---

## Outstanding Tasks

- Finish agent productivity optimization slice:
  - scaffold `docs/architecture/` ADRs and `docs/engineering/issues.md`
  - add slash command workflow commands under `.cursor/commands/`
  - reduce always-on rule context load and keep workflow guardrails intact
  - add local smoke script for fast verify loop
- Continue backlog from highest-priority `todo` item:
  - `STAB-004` in `docs/STABILITY_HARDENING_BACKLOG.md`

Priorities:
1. Keep security and tenant-isolation hardening first (`STAB-*` P0/P1 order).
2. Keep CLI/backend auth contracts stable while tightening workflow automation.
3. Keep docs/rules aligned so future agents do not re-discover the same context.

Known blockers:
- None hard-blocking; main risk is process drift when handoff/memory docs are missing or stale.

---

## Important Decisions

- ADR-0001: Preserve strict system boundary and systems-of-record integration model.
- ADR-0002: Capture accepted/rejected reference-app deviations so comparisons become delta-based.
- Continue using roadmap and stability backlog as primary prioritization sources.

---

## Current Risks

- Without maintained handoff + issues memory, sessions can regress into repeated planning.
- Template-heavy always-on rules can consume context budget if not scoped.
- Manual browser verification loops may slow iteration when scriptable smoke checks are sufficient.

---

## Important Files

- `AGENTS.md`
- `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`
- `docs/STABILITY_HARDENING_BACKLOG.md`
- `docs/CLI.md`
- `docs/CONNECTOR_EXTENSION.md`
- `.cursor/rules/*.mdc`

---

## Database Changes

Migrations: None in this handoff update.

Schema changes: None in this handoff update.

Seed data: None in this handoff update.

---

## APIs Changed

Endpoints: None in this handoff update.

Contracts: None in this handoff update.

Breaking changes: None in this handoff update.

---

## Testing Status

Passing:
- Previously shipped test suites recorded in roadmap decision log entries through 2026-08-06.

Failing:
- No known failing suite recorded in this handoff update.

Not tested:
- Workflow-documentation-only updates in this slice are not yet re-verified in CI.

---

## Deployment Status

Development: Active local development.

Testing: CI pipeline available for backend/frontend tests.

Production: No deployment action in this handoff update.

Rollback requirements:
- Documentation and command-layer changes are low-risk and revertable by file-level rollback.

---

## Next Recommended Prompt

Implement `STAB-004` from `docs/STABILITY_HARDENING_BACKLOG.md` with spec-first + TDD: write failing tests for API key RBAC/revoke/project validation, implement minimal backend changes, run focused backend tests, and update roadmap + HANDOFF + decision log when done.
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
