# Pick Stability Item

Claim the next stability hardening item and produce an execution-ready slice.

## Source

- `docs/STABILITY_HARDENING_BACKLOG.md`

## Steps

1. Find highest-priority backlog item with status `todo` (prefer `P0`, then `P1`).
2. Update that item status to `in_progress` and add a short progress note with date/session.
3. Return implementation-ready details:
   - Item ID and title
   - Problem
   - Acceptance criteria
   - Target files
   - Test plan
   - Required docs updates
4. Provide a ready-to-run implementation prompt that enforces spec-first and TDD.

## Constraints

- Claim only one item at a time.
- Do not start coding in this command.
