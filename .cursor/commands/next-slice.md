# Next Slice

Pick the next highest-leverage implementation slice from repository memory, then stop for user confirmation.

## Inputs to read first

1. `HANDOFF.md`
2. `docs/STABILITY_HARDENING_BACKLOG.md`
3. `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`

## Selection policy

1. Prefer highest-priority `todo` item (`P0` then `P1`).
2. If no `P0/P1` todo exists, pick highest-impact unfinished roadmap item.
3. Keep scope PR-sized and testable in one session.

## Output format

Return exactly:

- Selected item ID and title
- Why this item is next now
- Problem statement (2-4 lines)
- Acceptance criteria (bullet list)
- Files likely to change
- Test plan (focused commands)
- Out of scope for this slice
- Ready-to-run implementation prompt

## Constraints

- Do not implement yet.
- If two candidate items are equally valid, choose the one with lower coupling and faster verification.
- Keep recommendation grounded in repo docs, not chat memory alone.
