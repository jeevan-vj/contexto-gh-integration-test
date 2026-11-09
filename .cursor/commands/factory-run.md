# Factory run

Supervise one Contexto slice across separate roles. Skills are playbooks. `scripts/factory/check_gate.py` owns phase order. You do not implement while supervising.

Spec: [`docs/SOFTWARE_FACTORY.md`](../../docs/SOFTWARE_FACTORY.md).

## Inputs

- Slice request from the user, or the output of `/next-slice`
- Current dirty tree (do not revert unrelated files)

## Out of scope

- Factory graph inside LangGraph or the chat product
- Overnight GitHub-issue to PR
- Auto-commit or auto-push
- Default coder in an isolated worktree
- More than 2 fix-loops without stopping
- Custom Cursor `subagent_type` values

## Phase order

Do not invent transitions. Read `manifest.md` and run the gate. Exit 2 means stop and report the missing file.

```text
INIT → PLAN → HUMAN_CONFIRM → EXPLORE → RED → CODE → REVIEW → VALIDATE
  VALIDATE FAIL → FIX_LOOP (max 2) → VALIDATE
  VALIDATE PASS → HANDOFF → COMMIT (only if the user asks)
```

| Phase | Who | Skill / command | Gate before leaving |
| --- | --- | --- | --- |
| INIT | Parent | `python scripts/factory/init_run.py --run-id YYYYMMDD-slug --request "..."` | run folder exists |
| PLAN | `Task` generalPurpose | `.cursor/skills/factory-planner/SKILL.md` | `check_gate.py --phase plan` |
| HUMAN_CONFIRM | User | stop; show spec / AC / plan / contract | set `HUMAN_CONFIRM: yes` only after the user confirms |
| EXPLORE | `Task` explore × N | readonly | write `design.md` only for API / auth / tenancy / SSE |
| RED + CODE | Parent | `.cursor/skills/factory-coder/SKILL.md` plus `/spec-tdd` then implement | `check_gate.py --phase code` before CODE |
| REVIEW | `bugbot`; `security-review` if auth / tenant / connectors / credentials | `.cursor/skills/factory-reviewer/SKILL.md` | `check_gate.py --phase review` |
| VALIDATE | Fresh `Task` generalPurpose | `.cursor/skills/factory-validator/SKILL.md` plus `/verify-slice` | `check_gate.py --phase validate` |
| FIX_LOOP | Parent or Task | `.cursor/skills/factory-fix-loop/SKILL.md` | increment `fix_loops`; stop at 2 |
| HANDOFF | Parent | `/session-handoff` | `check_gate.py --phase handoff` (`Verdict: PASS`) |
| COMMIT | Parent | `/commit-slice` | only when the user asks |

## Supervisor rules

- Never implement, edit production tests, or mark `Verdict: PASS` in the same turn as supervision.
- Never merge planner and coder into one spawn.
- Validator must be a fresh Task. It cannot see your summary as evidence.
- Designer is not a separate skill. Fold a short `design.md` when the slice touches API, auth, tenancy, or SSE.
- User may `/stop` or "skip to X". Still run `check_gate.py` for the target phase. If it exits 2, refuse the skip.
- Copy spec / AC into the PR body or living doc. Do not commit the run folder unless the user opts in.

## Anti-drift

If the planner rejects the slice on the five product checks, stop. Do not start CODE.

## Output at each stop

- run id and current `manifest.md` status
- gate command and exit code
- files written
- next role and the exact prompt or Task to spawn
