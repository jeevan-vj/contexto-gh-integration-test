# Factory run artifacts

Each `/factory-run` writes a folder here. Skills are playbooks. `scripts/factory/check_gate.py` owns phase order.

## Layout

```text
.cursor/factory-runs/<YYYYMMDD-slug>/
  manifest.md
  user-request.md
  spec.md
  acceptance-criteria.md
  design.md
  implementation-plan.md
  implementation-log.md
  review-report.md
  validation-contract.md
  validation-report.md
  fix-brief.md
  final-report.md
```

`_templates/` is committed. Concrete runs are gitignored unless you opt a run into a PR.

## Commands

Create a run:

```bash
python scripts/factory/init_run.py --run-id 20261020-slice-name --request "the slice request"
```

Check a phase. Exit 0 proceeds. Exit 2 stops:

```bash
python scripts/factory/check_gate.py --run-id 20261020-slice-name --phase code
```

Phases: `plan`, `code`, `review`, `validate`, `handoff`.
