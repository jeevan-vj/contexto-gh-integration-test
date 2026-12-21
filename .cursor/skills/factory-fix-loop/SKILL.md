---
name: factory-fix-loop
description: Repair only the findings or failed checks assigned by the Contexto factory supervisor.
---

# Factory fix loop

Require a supervisor-assigned round and failure list under the [factory contract](../../../docs/SOFTWARE_FACTORY.md). Stop if the two-round budget is exhausted or the fix needs a contract change.

Reproduce the failure, add regression coverage and apply the smallest scoped fix. Rerun the affected checks. Record the round, findings, edits and results under `# Implementation` in `work.md`. Return control to the supervisor for independent review and fresh validation. Never weaken checks or certify your own fix.
