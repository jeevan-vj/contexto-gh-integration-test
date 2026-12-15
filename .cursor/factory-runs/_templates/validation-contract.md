# Validation contract

Planner fills every row. PASS means every required row has a runnable command and the validator records `exit=0` for it in `validation-report.md`.

Rules the gate enforces:

- `Required` must be `yes` or `no`. Resolve conditional rows (API, chat stream) to `yes`/`no` during planning.
- Every `yes` row must have a non-empty `Command`. The `code` gate fails otherwise.
- The validator must record one `<Criterion ID>: exit=0` line per `yes` row in `validation-report.md`. The `handoff` gate fails on any missing or non-zero exit.

| Criterion ID | Evidence | Command | Required |
| --- | --- | --- | --- |
| AC-1 | focused pytest / vitest | `pytest tests/test_x.py -q` | yes |
| TENANT | cross-tenant 401/403 test | `pytest tests/test_x.py -k tenant -q` | no |
| SSE | chat-stream-client tests; contract additive | `npm run test -- chat-stream-client` | no |
| PROPERTY | Hypothesis property for identity, scope, stream parsing or delta code | `HYPOTHESIS_PROFILE=ci pytest tests/properties -q` | no |
| DOCS | living doc / ADR / issues matches behavior | `git diff --stat docs` | yes |
| LINT | ruff, import contracts | `ruff check app tests && lint-imports` | yes |
