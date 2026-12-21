---
name: factory-validator
description: Verify a Contexto factory run in a fresh session and write its validation verdict.
---

# Factory validator

Require a fresh session and the [factory contract](../../../docs/SOFTWARE_FACTORY.md) `validate` gate. Run every command in `checks.md` yourself. Follow [/verify-slice](../../commands/verify-slice.md) and inspect required manual evidence. Never treat the implementation log as proof.

Write only `validation-report.md`. Record actual results, what each check proved and any blockers. Return failed IDs and commands to the supervisor. Do not change the checks, repair the slice or start a retry.
