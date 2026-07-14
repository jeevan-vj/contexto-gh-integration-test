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
