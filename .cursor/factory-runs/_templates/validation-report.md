# Validation report

Validator fills this in a fresh session. Do not trust `implementation-log.md` as evidence.

Record one line per `yes` row in `validation-contract.md`, using the exact exit code from running its command yourself:

```
AC-1: exit=0
DOCS: exit=0
LINT: exit=0
```

The `handoff` gate fails if any required criterion ID is missing or its exit is non-zero, even when `Verdict: PASS` is present.

Verdict: PENDING
