# Contexto verification strategy

Run `python3 scripts/verification/verify.py` from the repository root with one of:

- `plan --base HEAD`: inspect staged, unstaged and untracked changes. Use the merge base for branch work.
- `check`: check the mapping and generated files and run positive and negative gate tests.
- `run`: execute the impact plan. Start isolated dev services and seed ShopMax before browser tests.
  Use `--suite contract`, `--suite ai`, `--suite automation`, `--suite backend`, `--suite frontend`
  or `--suite browser` for focused evidence only. A named subset never replaces a required full run.
- `run --bot BOT-001`: require passing JUnit test names for every owned criterion. Repeat for earlier
  affected slices. Untested future features must fail, not count as implemented. Use a literal AC ID
  in a pytest parameter ID or test title. Manual usability observation remains a separate mandatory row.
- `ci --base HEAD`: run deterministic backend suites and Vitest with slice coverage checks.
- `sync`: regenerate skills, acceptance matrix and dev browser config after changing the contract.
  Edit the source in `scripts/verification/verify.py`, the ADR and this roadmap, not generated outputs.

Use [the matrix](ACCEPTANCE_MATRIX.md) and [scenarios](SCENARIOS.md) together. Capture the printed
JSON summary outside the checkout. The runner compares revision and diff before and after execution.
Never accept a previous summary as a substitute for an independent rerun. Add each required command
to the factory validation contract with its criterion ID and require the existing handoff gate.
For the uncoached usability check record the observer's verdict separately from automated checks.

## CI and review boundaries

Put all affected `BOT-NNN` IDs in the PR title and preserve them in the merge subject.
For direct pushes the runner reads commit subjects since the base. Locally pass `--bot` for
each slice. A bot-specific path or a change to core bot identifiers without a declaration blocks
the run. Detection is conservative, not a substitute for reviewing shared paths. Changed AC tags
in backend and frontend diffs also require evidence. Use the same ID on a deterministic pytest
or Vitest case for each browser journey. CI runs tagged backend test modules under `backend/tests`
named `test_*.py` in addition to the focused checks. A passing name proves execution, not that
the assertions are sufficient. Review the assertions independently.

For a factory run, add root-relative `ID: command` entries to `checks.md` before approval.
See [factory contract](../SOFTWARE_FACTORY.md). Include the matrix check, scoped run and any
live checks the change requires. Run type checking before the snapshot with
`npx tsc --noEmit --incremental false` to avoid updating tracked build state during verification.
Start the browser target via `./start-dev.sh` so the served application also targets :8100.
Do not run the browser suite against a separately built app with an unknown API target.

The [verification workflow](../../.github/workflows/verification.yml) fails on missing
evidence but does not set repository branch protection. Require its `contracts` job alongside
the existing CI jobs in the repository ruleset before relying on it to block merges.

2026-12-21 decision: CI checks mapping drift and deterministic suites on each PR. It cannot prove
live provider, migration, browser or worker behavior. The default browser config targets port 3000,
so the verification profile uses an already running development stack. Preserve the stricter factory
retry limit of two. Keep credentials and output artifacts out of version control.

Decision log, 2026-12-21. [ADR-0008](../architecture/ADR-0008-conversational-automation-bots.md) defines the proposed behavior and [31 acceptance criteria](../architecture/ADR-0008-conversational-automation-bots.md#acceptance-criteria). This plan does not accept the ADR or authorize deployment. No slice earns a pass from the plan itself.

Apply this gate to **every change that can affect a bot workflow**, including fixes, refactors, migrations, prompts, model settings, dependencies, shared chat, auth, retrieval, connector, worker, test and CI changes. Classify by behavior, not filenames. A change outside this scope follows the normal verification rules above.

### Slice order and test ownership

Work in order unless the PR documents why a prerequisite does not apply. Use full AC IDs in test names, parameter IDs or test titles. A range includes every intermediate criterion. Rerun earlier affected criteria on every later slice. An AC spanning slices stays open until all its cases pass.

1. **BOT-001 · Identity and storage** (AC-1.08, AC-1.09, AC-4.01). Prove concurrent first open, private scope, migration and legacy compatibility before exposing writes.
2. **BOT-002 · Workspace** (AC-1.01, AC-1.06, AC-1.07). Restore the right conversation, quote a message and reattach during a turn.
3. **BOT-003 · Intent and clarification** (AC-1.02, AC-1.05). Replay ambiguous, invalid and unsupported requests. Assert no mutation.
4. **BOT-004 · Confirmation** (AC-1.03, AC-1.04, AC-UX.01). Race confirmations, edit, cancel and reload. Phase 1 saves inactive routines only.
5. **BOT-005 · Dispatch** (AC-2.01 to AC-2.03). Verify signed delivery matching, deduplication, pause and revocation before enabling execution.
6. **BOT-006 · Investigation** (AC-2.04). Check actual scoped evidence IDs, unsupported claims and empty retrieval. No external writes.
7. **BOT-007 · Activity** (AC-2.05, AC-2.06, AC-UX.02). Test offline return, idle refresh, missing destination and stale acknowledgements. First pilot: monitoring only.
8. **BOT-008 · Review** (AC-3.01 to AC-3.03). Compare the exact approved revision and outgoing text against a provider double. Keep live publication off.
9. **BOT-009 · Reconciliation** (AC-3.04, AC-3.05). Simulate a changed issue and both outcomes of a lost response. Block further sends while uncertain.
10. **BOT-010 · Memory** (AC-4.06). Verify corrected and removed notes in subsequent model inputs. No bot memory writes to Qdrant.
11. **BOT-011 · Specialist lifecycle** (AC-4.02 to AC-4.05). Test reuse, origin routing and sibling isolation. Keep delegation disabled outside tests until BOT-012 passes.
12. **BOT-012 · Delegation limits** (AC-4.07, AC-4.08). Exercise parent pause, denied actions, deadlines, busy workers, retries and late completion.
13. **BOT-013 · Release rehearsal** (AC-UX.03 and all earlier ACs). Rerun the full matrix and record an uncoached operator walkthrough. Automated browser tests cannot substitute for this observation.

### Required on each change

1. **Before editing:** identify the BOT slice, affected ACs, preserved invariants, environments and negative cases in the change spec. If behavior lacks an AC, add it to the ADR before implementation. Obtain agreement on contract changes. For documentation-only changes with no behavior change, verify links, AC coverage and `git diff --check`; record why runtime tests do not apply.
2. **Red:** add or extend a regression test for each changed behavior. Run it against the previous implementation and capture the expected assertion failure. Collection errors, unavailable services and unrelated failures do not count. For behavior-preserving refactors, record a passing characterization baseline instead.
3. **Green:** rerun focused tests, then `/verify-slice` and the applicable checks below on the final diff. A follow-up edit invalidates affected results. Do not weaken assertions, remove negative cases, expand ignore lists or substitute snapshots of generated prose for behavior checks.
4. **Report:** attach the evidence record below to the PR or handoff. Before `/commit-slice`, check each changed AC against an executed test and each affected earlier safeguard against a regression result. A failed, skipped, missing or inconclusive required check blocks completion. State the blocker and next command. Never treat a green subset as release approval.

### Checks by impact

Run all matching rows. Use isolated test databases and synthetic fixtures. Local live checks target :3100 and :8100 only. No production credentials, volumes, queues or external comments.

- **Backend or shared contract:** from `backend`, run `pytest -q`, `ruff check app tests`, `lint-imports` and `HYPOTHESIS_PROFILE=ci pytest tests/properties -q`. Check 401, 403, inaccessible object 404, stale state 409 and invalid input 422 where applicable. Exercise both bot and existing dashboard/API paths.
- **Schema or concurrency:** on disposable Postgres, migrate an existing pre-change database and a fresh database to head. Verify null legacy links, preserved data, uniqueness under concurrent transactions and documented rollback or recovery. Exercise the local startup path separately if a backfill changes.
- **UI or chat contract:** from `frontend`, run `npm run test`, `npx tsc --noEmit`, `npm run build` and the guarded browser suite (`python3 scripts/verification/verify.py run --suite browser` from the root) against the isolated stack. Verify keyboard navigation, narrow layout, reload, reconnect and duplicate clicks. Follow the repository browser verification procedure for affected user flows. Record the tested URL and redacted evidence.
- **Dispatch, workers or publication:** run with Celery enabled on isolated infrastructure and with the background fallback. Deliver the same event concurrently, interrupt a worker and replay. Assert database row counts, destination, attempt versions and provider call counts, including timeouts. A synchronous mock alone cannot establish retry safety.
- **Retrieval, prompts, model or memory:** run deterministic recorded responses first, then the changed scenarios with the configured local model. Record model, settings, fixture revision, expected outcome, observed result and citations. Run the ShopMax and enterprise MSP scenarios in AGENTS.md for recall or isolation changes. Follow `/verify-slice` for incident memory and approvals.
- **Verification tooling:** prove a known failing fixture fails and a passing fixture passes. Preserve test discovery and inspect exclusions. Current CI excludes general integration tests, disables Celery in the backend job and does not run Playwright. Report these checks separately until CI executes them.

### Evidence required in the handoff or PR

Record the tested revision and any uncommitted diff, BOT and AC IDs, test names, red result or baseline, exact commands and environment, pass/fail/skip counts, scenario observations, provider write counts, evidence links, unresolved blockers and release decision. Keep secrets and private transcripts out of the record. Require a reviewer to compare the evidence with the final diff before promoting a phase.
