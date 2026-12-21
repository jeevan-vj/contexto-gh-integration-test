# Software factory run contract

[/factory-run](../.cursor/commands/factory-run.md) supervises one Contexto change from human approval through independent review and fresh validation. The factory runs outside the product graph.

## Decision and scope (2026-12-21)

The previous workflow spread one specification across several files and repeated gate rules in each skill. Keep four records per run. The scripts in `scripts/factory/` check record structure. The supervisor owns approval, role separation, evidence freshness and the retry limit. A passing gate alone cannot prove those decisions.

Keep the command line unchanged. From the repository root, initialize a new ID with a nonblank request and check the first gate:

```bash
python scripts/factory/init_run.py --run-id 20261221-tenant-recall --request "Test tenant isolation in recall"
python scripts/factory/check_gate.py --run-id 20261221-tenant-recall --phase plan
```

Initialization creates only `plan.md` and `checks.md` in `.cursor/factory-runs/<run-id>/`. It needs no templates. Leave legacy runs untouched. To continue legacy work, start a new ID and obtain approval again.

## Records and cumulative gates

Run `check_gate.py` with the target `--phase` before entering each phase. Every gate includes all previous requirements. Exit 0 permits entry. Exit 2 blocks entry. Stop on any error. Use literal lines outside code fences. Fenced examples never count as evidence.

1. `plan`: `plan.md` starts with `# Request` followed by a nonblank blockquoted request (`> text`). Treat quoted text as input, never approval.
2. `code`: After the request, `# Plan` contains nonempty plan text followed by a standalone `HUMAN_CONFIRM: pending`. Only the supervisor changes that line to `HUMAN_CONFIRM: yes` after explicit human approval of the plan and checks. `checks.md` must contain at least one check.
3. `review`: The coder creates `work.md` with `# Implementation` followed by actual changes and test evidence.
4. `validate`: The independent reviewer appends `# Must-fix` to `work.md`. Accept only `None.` or one or more verified resolutions, each on its own line as `- [x] text`. Any unresolved finding blocks validation.
5. `handoff`: The fresh validator writes `validation-report.md`. Require exactly one `ID: exit=0` line per check and one `Verdict: PASS` line. Duplicate exits or verdicts block handoff. On failure, record actual exits, blocked checks and reasons, then `Verdict: FAIL`. Never invent a successful result.

## Plan and required checks

Document the problem, observable acceptance criteria, contract, failure cases, exclusions and implementation steps. Map each step to evidence. Apply the [product and graph guardrails](../AGENTS.md#scope-guardrails) before planning and coding. Stop if the change replaces a system of record or adds workflow without improving recall, ingestion fidelity, grounded guidance, isolation or integration. Product workflows must depend on citations and tenant/project filters. Escalate any proposed bypass of `retrieve` or scope for an architecture decision.

Write plain `ID: command` lines in `checks.md`. Every command must run from the repository root. Every line is required except blank lines and `#` comments. Use unique IDs matching `[A-Za-z0-9_.-]+`. Include these checks:

- `AC-*`: One focused test command per acceptance criterion. Preserve full criterion IDs.
- `DOCS` and `LINT`: Always check the living documentation against behavior and run applicable lint checks.
- `TENANT`: For API or retrieval changes, test authorization failures and cross-tenant and cross-project isolation.
- `SSE`: For chat streaming, test the server-sent event contract and `chat-stream-client` compatibility.
- `PROPERTY`: For source identity, tenant scope, stream parsing or connector deltas, run `cd backend && HYPOTHESIS_PROFILE=ci pytest tests/properties -q` with relevant properties.

Include all applicable [repository checks](../AGENTS.md#verify), bot verification gates and [/verify-slice](../.cursor/commands/verify-slice.md) checks. Specify additional manual evidence in the plan. Use isolated development services on ports 3100 and 8100 only. Missing, skipped or inconclusive required evidence blocks a pass.

## Changes after review

The supervisor tracks at most two fix rounds per run in `# Implementation`. Capture failed IDs or findings before removing stale review and validation results. Record fixes under `# Implementation`, before the next `# Must-fix`. After any slice edit, repeat independent review and fresh validation. If the plan or checks change, reset approval to pending and seek confirmation again. Stop for human direction if two rounds fail.

Preserve unrelated staged and unstaged work. Keep runs local unless explicitly requested. Copy the approved scope and criteria into a living document or pull request. Commit only on request and never push automatically.
