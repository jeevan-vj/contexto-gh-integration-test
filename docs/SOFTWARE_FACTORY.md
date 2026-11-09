# Contexto Software Factory (agent operating model)

Date: 2026-09-02 (v1 landed 2026-10-20)  
Status: v1 landed  
Source pattern: [OpenClaw software-factory-codex-plugin](https://github.com/conmeara/software-factory-codex-plugin)  
Product boundary: this factory builds **Contexto**. It is not a product feature, overnight ticket→PR bot, or LangGraph agent swarm.

## Problem

The current Cursor loop (`/spec-tdd` → implement → `/verify-slice` → `/session-handoff`) is the right shape, but it is one agent wearing every hat. Plans die with the chat. Review and validation are the same session that wrote the code. There is no PASS/FAIL artifact, so “looks good” is the gate.

OpenClaw’s factory is three layers, not “more agents”:

1. **Supervisor** owns phase order, run IDs, retries, human gates.
2. **Role skills** own one job each (plan / design / code / review / validate / fix).
3. **Durable artifacts + scripts** are the memory and the gates. Code checks files exist and validator said PASS. The LLM does not decide what phase comes next.

The plugin itself does **not** enforce order. That is the whole point: skills are playbooks; orchestration is deterministic.

## User story

As a Contexto maintainer, I can start `/factory-run` with a slice request and get a bounded spec, failing tests, implementation, independent review, and a PASS/FAIL validation report — produced by **separate agent sessions** that cannot silently skip a gate.

## Architecture (v1)

```text
You
  │
  ▼
Parent Cursor agent  ──────────  Factory Supervisor
  │                              (never implements while supervising)
  │  Task(explore) × N           parallel readonly discovery
  │  Task(generalPurpose)        planner  — no production edits
  │  Task(generalPurpose)        designer — optional, no production edits
  │  parent (Agent mode)         coder    — dirty-tree aware, TDD
  │  Task(bugbot | security-review)
  │  Task(generalPurpose)        validator — FRESH, no production edits
  │  Task(generalPurpose)        fix-loop — only fix-brief items
  │
  ▼
.cursor/factory-runs/<run-id>/   artifacts
scripts/factory/check_gate.py    deterministic phase gates
```

Cursor cannot register custom `subagent_type` values. Roles are **prompt + skill + artifact contract** on top of existing Task types (`explore`, `generalPurpose`, `bugbot`, `security-review`, `shell`).

### Why coder stays on the parent

OpenClaw keeps coder as a **persistent session** (`mode: session`, `thread: true`) and validator as a **fresh run**. In Cursor:

- Parent already sees the dirty tree, user interrupts, and browser tools.
- `Task` subagents do not inherit this conversation; they need the full prompt + run folder.
- Isolated worktrees (`best-of-n-runner`) are v2 — they fight the “work with current dirty tree” rule.

Validator **must** be a fresh Task so it cannot trust the implementer’s summary.

## Phase machine

Deterministic. Supervisor reads `manifest.md` + `check_gate.py`; it does not invent transitions.

```text
INIT
  → PLAN          (planner Task; no prod code)
  → HUMAN_CONFIRM (mandatory; same as /spec-tdd stop)
  → EXPLORE       (parallel explore Tasks; design.md if API/auth/tenancy/SSE)
  → RED           (parent writes failing tests from validation-contract)
  → CODE          (parent implements plan only)
  → REVIEW        (bugbot; security-review if auth/tenant/connectors)
  → VALIDATE      (fresh Task; PASS/FAIL)
       FAIL → FIX_LOOP (max 2) → VALIDATE
       PASS → HANDOFF
  → COMMIT        (only if user asks; /commit-slice)
```

Human gates:

- After PLAN (required).
- After VALIDATE PASS before commit (required, existing).
- Anytime: user `/stop` or “skip to X”.

## Role contracts

| Role | Cursor mechanism | May edit prod code? | Writes | Must not |
| --- | --- | --- | --- | --- |
| Supervisor | Parent | No while supervising | `manifest.md` status | Implement, skip gates, merge plan+code in one spawn |
| Planner | `Task` generalPurpose | No | `spec.md`, `acceptance-criteria.md`, `implementation-plan.md`, `validation-contract.md` | Production edits |
| Explorer | `Task` explore × N | No | notes into `design.md` or plan risks | Edits |
| Designer | `Task` generalPurpose | No | `design.md` | Production edits; skip if slice is local/obvious |
| Coder | Parent | Yes, plan only | code, tests, `implementation-log.md` | Expand scope; mark validation PASS |
| Reviewer | `bugbot` + optional `security-review` | No | `review-report.md` | Decide PASS/FAIL |
| Validator | Fresh `Task` generalPurpose | No | `validation-report.md`; `fix-brief.md` on FAIL | Fix code; trust implementer log |
| Fix-loop | Parent or Task | Yes, brief only | targeted code + log | Broad refactors; edit validation-report |
| PR writer | Parent `/commit-slice` | Commit only when asked | `final-report.md` | Push; commit unrelated dirty files |

OpenClaw rules we keep verbatim:

- Planner: every AC testable; every implementation task maps to validation.
- Reviewer: behavior not taste; must-fix vs optional; does not own PASS/FAIL.
- Validator: fresh mindset; FAIL if a required check cannot run.
- Fix-loop: only failed criteria; re-validate in a fresh session.

## Artifact folder

```text
.cursor/factory-runs/<run-id>/
  manifest.md
  user-request.md
  spec.md
  acceptance-criteria.md
  design.md
  implementation-plan.md
  implementation-log.md
  review-report.md
  validation-contract.md
  validation-report.md
  fix-brief.md
  final-report.md
```

Run id: `YYYYMMDD-<slug>` (example `20260902-incident-rail`).

`.cursor/factory-runs/_templates/` is committed. Concrete runs are gitignored except when the user wants a run in the PR (opt-in). Spec/AC still get copied into the PR body / living doc so they survive without committing the whole run folder.

### Validation contract (Contexto-specific)

Planner must fill:

| Criterion ID | Evidence | Command |
| --- | --- | --- |
| AC-* | mapped 1:1 from acceptance-criteria | focused pytest / vitest |
| TENANT | cross-tenant 401/403 if API | pytest isolation tests |
| SSE | event contract unchanged or additive | `chat-stream-client` tests if chat |
| DOCS | living doc / ADR / issues as required | file exists + matches behavior |
| LINT | touched files | ReadLints / ruff / vitest as applicable |

PASS = every required row satisfied. Manual evidence only if the contract lists it.

## Gate script (the non-LLM part)

`scripts/factory/check_gate.py --run-id <id> --phase <plan|code|review|validate|handoff>`

| Phase | Required files | Extra |
| --- | --- | --- |
| `code` | spec, AC, plan, validation-contract | HUMAN_CONFIRM noted in manifest |
| `review` | implementation-log | git diff non-empty for slice paths |
| `validate` | review-report with no unanswered must-fix | — |
| `handoff` | validation-report verdict `PASS` | — |

Exit 0 = proceed. Exit 2 = supervisor must stop and report the missing gate. Do not let the model “decide it’s fine”.

## Mapping to existing commands

Do not replace them. Factory is the supervisor that **calls** them.

| Existing | Factory phase |
| --- | --- |
| `/next-slice` | optional INIT input |
| `/spec-tdd` | PLAN + RED (planner Task + parent tests) |
| implement | CODE |
| `/verify-slice` | body of VALIDATE (validator still writes PASS/FAIL file) |
| `/session-handoff` | HANDOFF |
| `/commit-slice` | COMMIT |

## Out of scope (v1)

- Putting a factory graph inside LangGraph / chat product.
- Overnight GitHub-issue → PR autonomy.
- Beads, Gas City, OpenClaw ACP, Codex plugin install.
- Custom Cursor `subagent_type` registrations.
- Isolated git worktrees (`best-of-n-runner`) as default coder.
- Auto-commit / auto-push.
- More than 2 fix-loops without stopping for the user.

## v1 files (landed 2026-10-20)

- `.cursor/commands/factory-run.md` — supervisor playbook
- `.cursor/skills/factory-planner/SKILL.md`
- `.cursor/skills/factory-coder/SKILL.md`
- `.cursor/skills/factory-reviewer/SKILL.md`
- `.cursor/skills/factory-validator/SKILL.md`
- `.cursor/skills/factory-fix-loop/SKILL.md`
- `.cursor/factory-runs/_templates/*.md`
- `.cursor/factory-runs/README.md`
- `scripts/factory/init_run.py`
- `scripts/factory/check_gate.py`
- `.gitignore` entry for `.cursor/factory-runs/*` except `_templates/` and `README.md`
- Tests: `backend/tests/test_factory_gate.py`
- Pointer + decision log in `docs/AI_DEVELOPMENT_WORKFLOW.md`
- `AGENTS.md` pointer under Agent Rituals

Designer is **not** a separate skill in v1. Supervisor skips or folds a short `design.md` when the slice touches API/auth/tenant/SSE.

## v2 (later)

- `best-of-n-runner` worktree for slices that must not touch the dirty tree.
- Evidence-map review (OpenClaw ClawSweeper: owner, sibling, tests, shipped behavior).
- Repair Doctrine encoded in coder/fix-loop (net-neutral LOC, absorb into owner).
- `summarize_factory_run.py` for HANDOFF.md paste.

## Decision

**2026-09-02:** Adopt OpenClaw’s three-layer factory (supervisor / role skills / artifact gates) on Cursor Task primitives. Keep coder on the parent; keep validator as a fresh Task. Do not add factory orchestration to the product graph.

**2026-10-20:** Landed v1. Skills are playbooks. `scripts/factory/check_gate.py` owns transitions (exit 2 stops the supervisor). Planner and coder copy the five product anti-drift checks. No LangGraph, chat, or API changes.

Impacted files: `.cursor/commands/factory-run.md`, `.cursor/skills/factory-*`, `.cursor/factory-runs/`, `scripts/factory/`, `backend/tests/test_factory_gate.py`, `.gitignore`.

Constraints:

- Product north star and constrained LangGraph unchanged.
- Human confirm after plan; commit only when asked.
- Dirty-tree rule preserved.
- Scripts own phase order; models do not.
