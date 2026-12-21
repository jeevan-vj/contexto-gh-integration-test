# Verify Slice

Run verification for the current slice and report exactly what is and is not verified.

Start with `python3 scripts/verification/verify.py check` and `python3 scripts/verification/verify.py plan` from the repository root. Supply the merge base with `--base` for branch changes and repeat `--bot` for each affected slice. Follow [the impact rules](../../docs/verification/STRATEGY.md). A plan is not test evidence.

## Verification order

1. Run focused tests for touched backend/frontend/cli files.
2. If available, run local smoke script:
   - `bash scripts/smoke.sh`
3. If smoke script is unavailable, run fallback checks:
   - `GET /api/local/health` for target tenant
   - relevant CLI doctor/ask check when CLI is in scope
4. Run lint diagnostics for touched files.
5. For user-facing connector, chat, citation or delete changes, run the browser pass in `.cursor/skills/contexto-browser-verification/SKILL.md` after the scripted checks.
6. For incident memory, approval, or context-graph changes, run the Northline consultancy verification in `docs/eval/CONSULTANCY_DEMO.md`. The backend half is `python scripts/seed_consultancy_demo.py --check` through `dev-env.sh`. Add `--expect-approval` after Resolve & Save to Memory.
7. Run `python3 scripts/verification/verify.py run` with the same base and slice arguments on the final diff for runtime changes. Use the development stack only. Record missing infrastructure as blocked. Use focused suites for diagnosis, never as proof that omitted checks passed.

## Required output

- Commands executed
- Pass/fail per command
- What behavior is now verified
- What behavior remains unverified
- Any blockers with exact failing step

## Completion gate

Before claiming done:

- Ensure docs touched for contract/behavior changes
- Ensure `HANDOFF.md` is updated for milestone or stable stopping point
- Offer `/commit-slice` as next step

## Constraints

- Prefer scriptable smoke and API checks before browser/manual checks.
