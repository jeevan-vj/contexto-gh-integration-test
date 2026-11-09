---
name: factory-fix-loop
description: >-
  Fixes only the failed validation-contract rows listed in fix-brief.md. Use
  when /factory-run is in FIX_LOOP after a validator FAIL. Max two loops, then
  stop for the user.
---

# Factory fix-loop

You change only items in `fix-brief.md`. Then a fresh validator runs again.

Read `fix-brief.md` and `validation-report.md`. Do not edit `validation-report.md`.

## Limits

- Maximum 2 fix-loops. If `manifest.md` already has `fix_loops: 2`, stop and return to the user.
- Increment `fix_loops` in `manifest.md` at the start of this loop.
- No broad refactors, dependency upgrades, or extra features.

## Work

1. Reproduce each failed criterion with the command in the brief.
2. Write or update a failing test if the brief is a missing test.
3. Apply the smallest fix.
4. Append what changed to `implementation-log.md`.
5. Stop. Supervisor starts a fresh validator Task.

## Must not

- Edit `validation-report.md` or rewrite the contract to drop failed rows
- Mark `Verdict: PASS`
- Commit or push
- Touch files outside the brief unless a compile/import error blocks the listed fix
