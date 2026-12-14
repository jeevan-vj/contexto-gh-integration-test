# AI-assisted development workflow

This workflow captures the operating model that has produced the best results in Contexto chats: explore first, split work into small verified slices, keep tests and docs in the same change, and preserve decisions for future agents.

## Default loop

1. **Clarify the slice**
   - Convert the request into one PR-sized user story.
   - Write observable acceptance criteria.
   - Name the API contract, SSE contract, function signature, or UI behavior being changed.
   - Declare out-of-scope work before implementation starts.

2. **Explore in parallel**
   - Use readonly subagents for broad discovery.
   - Split discovery by concern:
     - backend extension points
     - frontend integration points
     - existing tests and docs to mirror
     - security or tenant-isolation risks when relevant
   - Require concrete file paths, symbols, current behavior, and risks in each report.

3. **Write tests first**
   - Backend changes get `pytest` coverage in `backend/tests/`.
   - Frontend behavior gets focused component/hook tests, and Playwright only for user flows.
   - Every acceptance criterion maps to at least one test.
   - Include negative cases for auth, authorization, tenant isolation, validation, and provider failures.

4. **Implement the smallest passing change**
   - Follow existing repo patterns before adding abstractions.
   - Keep schema, API, frontend types, docs, and tests in the same slice when contracts change.
   - Avoid compatibility shims for unshipped branch-only behavior; replace it cleanly.

5. **Verify and review**
   - Run the narrowest relevant suite first, then broaden when shared behavior changed.
   - Use Bugbot or security review for auth, API keys, connector credentials, tenant isolation, file access, or webhook processing.
   - Do not report done without stating what was verified and what was not run.

6. **Document the result**
   - Update the relevant living doc in `docs/`.
   - Record architecture decisions, tradeoffs, implementation problems, and constraints future agents must preserve.
   - Link roadmap items when the change maps to `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`.

## Command activation layer

Use command docs to activate the workflow quickly instead of rewriting prompts each session:

- `/.cursor/commands/next-slice.md` - pick next highest-value item from handoff and backlog docs.
- `/.cursor/commands/spec-tdd.md` - produce spec and failing tests before implementation.
- `/.cursor/commands/verify-slice.md` - run focused verification and report tested/not-tested scope.
- `/.cursor/commands/session-handoff.md` - update `HANDOFF.md` and living docs at stable stopping points.
- `/.cursor/commands/commit-slice.md` - stage/commit only the current slice when user asks.
- `/.cursor/commands/adr-new.md` - scaffold ADR records in `docs/architecture/`.
- `/.cursor/commands/stab-pick.md` - claim next `STAB-*` item and prepare implementation prompt.
- `/.cursor/commands/factory-run.md` - supervise a multi-role slice; `scripts/factory/check_gate.py` owns phase order.

Recommended fast path:

1. `/next-slice`
2. `/spec-tdd`
3. implement
4. `/verify-slice`
5. `/session-handoff`
6. `/commit-slice` (only when requested)

Multi-role factory (v1 landed): [`docs/SOFTWARE_FACTORY.md`](SOFTWARE_FACTORY.md). `/factory-run` supervises specialized Cursor Tasks around this same loop. It does not replace the commands above and is not a product graph.

## Prompt templates

### Exploration prompt

```text
Explore only. Do not edit.

Repository: /Users/jeevan.wijerathna/datacom/Contexto
Task: <feature or bug>
Focus: <files, subsystem, or behavior>

Return:
1. Current behavior and relevant file paths.
2. Key functions, types, endpoints, and event contracts.
3. Existing tests/docs to mirror.
4. Risks, edge cases, and recommended test matrix.
```

### Implementation prompt

```text
Implement this PR-sized slice only.

Acceptance criteria:
- <criterion>
- <criterion>

Contract:
- <endpoint / schema / SSE event / function signature>

Tests first:
- Add failing tests for each criterion.
- Run the focused tests and confirm they fail for the intended reason.

Then implement, verify, and update the relevant docs/decision log.
Do not include unrelated files.
```

### Commit prompt

```text
Stage only the files changed for this slice.
Exclude unrelated dirty files.
Use a concise message that explains why the change exists.
Run git status after commit.
Do not push unless explicitly requested.
```

## Contexto-specific high-value patterns

- **Agent modes:** keep `backend/app/agents/modes.py`, backend schemas, frontend types, `AgentModePicker`, mode result rendering, tests, and `docs/AGENT_MODES.md` in sync.
- **Connectors:** follow `docs/CONNECTOR_EXTENSION.md`; never bypass tenant/project scoping or the existing ingestion path.
- **Chat streaming:** preserve the SSE event contract and protect against local models returning JSON wrappers during streaming.
- **Security:** every tenant-scoped query needs access enforcement and tests for cross-tenant denial.
- **Dirty branches:** summarize existing uncommitted changes before starting new work and commit small coherent slices.

## Decision log entry

### 2026-07-15: Persistent AI development workflow

**Impacted components:** `.cursor/rules/`, `docs/AI_DEVELOPMENT_WORKFLOW.md`, agent/chat/connector development process.

**Decision:** Capture the productive Cursor workflow as a durable repo document plus focused Cursor rules. Future agents should default to spec-first, test-first, parallel exploration, narrow implementation, verification, and living docs.

**Why:** Previous sessions showed strong results when backend/frontend/tests/docs were explored separately before implementation. The main productivity loss came from re-explaining the same workflow and risking broad edits in a large dirty branch.

**Constraints to preserve:**
- Keep non-trivial work PR-sized.
- Keep tests and docs in the same slice as behavior changes.
- Prefer focused rules over one large generic rule.
- Treat documentation updates as part of completion, not follow-up work.

### 2026-08-06: Workflow activation and repository memory scaffolding

**Impacted components:** `.cursor/commands/`, `.cursor/rules/`, `HANDOFF.md`, `docs/architecture/`, `docs/engineering/issues.md`, `AGENTS.md`, `docs/AI_DEVELOPMENT_WORKFLOW.md`.

**Decision:** Move repetitive planning/verification rituals into slash command docs, create missing continuity artifacts (`HANDOFF.md`, ADR directory, engineering issues log), and reduce template-heavy always-on rule load.

**Why:** Sessions repeatedly re-planned from scratch despite strong process docs. Missing handoff/ADR/issues artifacts and broad always-on rules created context overhead and memory drift.

**Constraints to preserve:**
- Keep product boundary and spec-first TDD guardrails as always-on behavior.
- Keep architectural decisions and hard bug learnings in repository docs, not chat-only memory.
- Prefer scriptable verification before browser-only checks unless the task is explicitly visual.

### 2026-09-02: Software factory as Cursor supervisor, not product agents

**Impacted components:** `docs/SOFTWARE_FACTORY.md` (spec). v1 files landed 2026-10-20.

**Decision:** Adopt OpenClaw’s three-layer factory (supervisor / one-job skills / durable artifacts + gate scripts) using existing Cursor Task types. Coder stays on the parent agent (dirty-tree aware). Validator is a fresh Task that cannot edit production code. Phase order is owned by `check_gate.py`, not the model. Do not put factory orchestration in LangGraph.

**Why:** One agent wearing planner+coder+reviewer+validator lets plans die in chat and lets “looks good” substitute for PASS/FAIL. OpenClaw’s plugin itself does not enforce order. That split is the useful part.

**Constraints to preserve:**
- Factory builds Contexto; it is not a chat/product feature or overnight PR bot.
- Human confirm after plan; commit only when asked.
- Max two fix-loops, then stop.
- No custom `subagent_type`; map onto `explore` / `generalPurpose` / `bugbot` / `security-review`.

### 2026-10-20: Factory v1 skills and gate scripts

**Impacted components:** `.cursor/commands/factory-run.md`, `.cursor/skills/factory-*`, `.cursor/factory-runs/`, `scripts/factory/init_run.py`, `scripts/factory/check_gate.py`, `backend/tests/test_factory_gate.py`, `.gitignore`, `AGENTS.md`.

**Decision:** Land role skills as playbooks. `check_gate.py` exits 2 when a phase is missing artifacts, `HUMAN_CONFIRM`, unanswered must-fix items, or `Verdict: PASS`. Planner and coder repeat the five product anti-drift checks before writing artifacts or code.

**Why:** Always-on goal rules did not stop one chat from planning, coding, reviewing, and declaring success.

**Constraints to preserve:**
- Skills do not choose the next phase.
- Planner and validator do not edit production code.
- Validator is a fresh Task and ignores `implementation-log.md` as evidence.
- No factory nodes in the product LangGraph.

### 2026-12-15: Deterministic guardrails before rule text

**Impacted components:** `backend/pyproject.toml` (`[tool.ruff]`, `[tool.importlinter]`, dev extras), `.github/workflows/ci.yml`, `backend/tests/test_static_contracts.py`, `backend/app/timeutil.py`, `backend/app/security/tenant.py`, `backend/app/models/db.py`, connector syncers, `AGENTS.md`, `.cursor/rules/{backend,ingestion,feature-workflow}.mdc`.

**Decision:** Enforce repeatable agent mistakes with ruff and import-linter instead of rule text. Ruff selects `F`, `I`, `DTZ`, `PLC0415` and `TID251`. Banned APIs: `qdrant_client` outside `app/vectordb` (tenant filters live there) and `datetime.datetime.utcnow` (use `utc_now_naive()`). import-linter contracts: only `app.api` and entrypoints import `app.api`; `app.models` depends only on config; `app.security` does not depend on agents, connectors or ingestion. CI runs both before pytest, and `test_static_contracts.py` runs them under pytest so local agent loops see failures.

**Problems found:**
- The prose datetime rule in `AGENTS.md` and `backend.mdc` said to compare against aware `datetime.now(UTC)`. The code stores and compares naive UTC. The lint now carries the single rule.
- The `utcnow` ban caught 37 `default=datetime.utcnow` column defaults that `DTZ003` misses because they are references, not calls.
- `ingestion.mdc` showed a direct `qdrant_client` example, which taught the pattern the ban targets.
- `app/security/query_scope.py` imported `resolve_tenant_project` from `app/api`. Moved to `app/security/tenant.py`.
- `app/indexing`, `app/mcp` and `app/rag` had no `__init__.py`, so import-linter could not see them.
- CI used Python 3.11 while `requires-python >= 3.12`.

**Baseline (debt list, shrink only):** six direct Qdrant callers in `per-file-ignores` (step 2 moves them behind `app/vectordb`); 61 existing inline imports marked `# noqa: PLC0415`; `app/llm/factory.py` and `app/connectors/syncers/__init__.py` keep lazy imports for optional extras.

**Constraints to preserve:**
- Do not add files to the `TID251` baseline or new `# noqa: PLC0415` without a circular-import or optional-dependency reason.
- When a rule duplicates a check, delete the rule text and point to the check.
