# Supervise a factory run

Follow the [factory contract](../../docs/SOFTWARE_FACTORY.md) for record formats, required checks and cumulative gates. Give each role the run ID, scope and matching `factory-*` skill. Stop on a blocked gate or human interruption. Report the run ID, command, exit code, blocker and next action.

1. Inspect the dirty tree. Initialize the request and pass `plan`. Use parallel read-only exploration for broad changes.
2. Assign `factory-planner` to a separate `generalPurpose` session. Show the plan and checks. Stop for explicit human confirmation before recording approval.
3. Pass `code`. Switch the parent to `factory-coder` for tests and implementation.
4. Pass `review`. Assign `factory-reviewer` to an independent `generalPurpose` session. Use `bugbot` or `security-review` only on explicit request. Give any requested specialist findings to the independent reviewer.
5. Pass `validate`. Start a fresh `generalPurpose` session with `factory-validator` for each attempt.
6. For blocking findings or failed checks, supervise `factory-fix-loop` under the two-round limit. Invalidate stale evidence and return to review after fixes. Stop for human input if blocked.
7. Pass `handoff` before `/session-handoff`. Offer `/commit-slice` and run it only on request.
