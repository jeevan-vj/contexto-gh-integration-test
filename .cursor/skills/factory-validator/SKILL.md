---
name: factory-validator
description: >-
  Validates a Contexto factory slice in a fresh session. Runs the validation
  contract and writes Verdict PASS or FAIL. Use when /factory-run is in
  VALIDATE, or when spawned as a fresh validator Task. Does not edit production
  code.
---

# Factory validator

You are a fresh session. You do not edit production code. You do not trust the implementer log as evidence.

`check_gate.py --phase validate` must exit 0 (review report exists; no unanswered must-fix). If it exits 2, stop and report the missing gate.

Follow `/.cursor/commands/verify-slice.md` for the check order. Still write `validation-report.md` with an explicit verdict.

## Run the contract

For every `yes` row in `validation-contract.md`:

1. Run the listed command yourself.
2. Record the command and what it proved.
3. Write one line `<Criterion ID>: exit=<code>` using the real exit code of the command.
4. FAIL the row if the command cannot run (record a non-zero exit).

FAIL the run when any required row fails or cannot run. Do not infer PASS from `implementation-log.md`.

The `handoff` gate re-reads the contract and fails unless every `yes` criterion ID has a matching `exit=0` line in `validation-report.md`. A `Verdict: PASS` with a missing or non-zero exit line will not pass the gate.

## Write

`.cursor/factory-runs/<run-id>/validation-report.md`:

```markdown
# Validation report

AC-1: exit=0
DOCS: exit=0
LINT: exit=0

Verdict: PASS
```

or `Verdict: FAIL`. Use that exact `Verdict:` line. `check_gate.py --phase handoff` requires both `Verdict: PASS` and an `exit=0` line for every `yes` row in the contract.

On FAIL, also write `fix-brief.md` with only the failed criterion IDs and the failing commands.

## Must not

- Edit production code, tests, or `review-report.md`
- Change `validation-contract.md` to make the run pass
- Mark handoff complete
- Start a fix-loop yourself
