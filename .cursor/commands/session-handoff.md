# Session Handoff

Prepare a concise continuation handoff for the next agent session.

## Required updates

1. Update `HANDOFF.md` with:
   - current branch
   - current milestone
   - completion percentage
   - completed work
   - current state
   - outstanding tasks and priorities
   - risks
   - testing status
   - next recommended prompt
2. Update one relevant living doc in `docs/` with decisions, tradeoffs, and constraints from this session.
3. If an architectural decision changed, create or update ADR under `docs/architecture/`.
4. If a difficult bug was solved, append entry to `docs/engineering/issues.md`.

## Output format

- Files updated
- One-paragraph milestone summary
- Ready-to-copy next prompt

## Constraints

- Keep concise.
- Reference ADRs/issues docs instead of duplicating deep implementation details.
