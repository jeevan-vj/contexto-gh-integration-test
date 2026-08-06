# Spec TDD

Before implementation, convert the requested change into a concrete spec and failing tests.

## Steps

1. Write a short spec with:
   - Problem / user story
   - Acceptance criteria
   - Contract surface (API, schema, SSE, function signatures, or UI behavior)
   - Edge cases and failure modes
   - Out of scope
2. Map each acceptance criterion to at least one test.
3. Add failing tests first (red).
4. Run only the focused tests and confirm they fail for the intended reason.
5. Stop and present:
   - spec
   - failing test evidence
   - implementation plan

## Required checks

- Tenant isolation and auth paths where relevant
- Negative cases (401/403/422/provider failure) where relevant
- No implementation code before test failure is confirmed

## Constraints

- Keep to one PR-sized slice.
- Do not continue to implementation unless user confirms.
