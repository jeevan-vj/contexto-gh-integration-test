"""Factory gate scripts own phase order. Models do not."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECK_GATE = ROOT / "scripts" / "factory" / "check_gate.py"
INIT_RUN = ROOT / "scripts" / "factory" / "init_run.py"
TEMPLATES = ROOT / ".cursor" / "factory-runs" / "_templates"

RUN_ID = "20261020-factory-gate"
REQUIRED_ARTIFACTS = (
    "manifest.md",
    "user-request.md",
    "spec.md",
    "acceptance-criteria.md",
    "design.md",
    "implementation-plan.md",
    "implementation-log.md",
    "review-report.md",
    "validation-contract.md",
    "validation-report.md",
    "fix-brief.md",
    "final-report.md",
)
CODE_PHASE_FILES = (
    "spec.md",
    "acceptance-criteria.md",
    "implementation-plan.md",
    "validation-contract.md",
)


def _run(script: Path, *args: str, root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), "--root", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


CONTRACT_WITH_COMMANDS = (
    "# Validation contract\n\n"
    "| Criterion ID | Evidence | Command | Required |\n"
    "| --- | --- | --- | --- |\n"
    "| AC-1 | focused pytest | pytest tests/test_x.py -q | yes |\n"
    "| TENANT | cross-tenant 403 | pytest tests/test_x.py -k tenant -q | yes |\n"
    "| DOCS | living doc updated | git diff --stat docs | yes |\n"
    "| LINT | ruff clean | ruff check app | yes |\n"
)

REPORT_ALL_GREEN = (
    "# Validation report\n\n"
    "AC-1: exit=0\n"
    "TENANT: exit=0\n"
    "DOCS: exit=0\n"
    "LINT: exit=0\n\n"
    "Verdict: PASS\n"
)


def _seed_run(root: Path, *, confirm: bool = False, extra: dict[str, str] | None = None) -> Path:
    run_dir = root / ".cursor" / "factory-runs" / RUN_ID
    run_dir.mkdir(parents=True, exist_ok=True)
    status = "HUMAN_CONFIRM: yes" if confirm else "HUMAN_CONFIRM: pending"
    _write(run_dir / "manifest.md", f"# Manifest\n\n{status}\n")
    for name in CODE_PHASE_FILES:
        _write(run_dir / name, f"# {name}\n\nFilled.\n")
    # Default to a contract that satisfies the P0 command check so existing
    # later-phase tests keep exercising only their own concern.
    _write(run_dir / "validation-contract.md", CONTRACT_WITH_COMMANDS)
    if extra:
        for name, text in extra.items():
            _write(run_dir / name, text)
    return run_dir


class TestFactoryScriptsExist:
    def test_gate_scripts_are_present(self):
        assert CHECK_GATE.is_file(), "scripts/factory/check_gate.py must exist"
        assert INIT_RUN.is_file(), "scripts/factory/init_run.py must exist"

    def test_committed_templates_are_present(self):
        assert TEMPLATES.is_dir(), ".cursor/factory-runs/_templates must exist"
        for name in REQUIRED_ARTIFACTS:
            assert (TEMPLATES / name).is_file(), f"missing template {name}"


class TestInitRun:
    def test_init_run_copies_templates_into_run_folder(self, tmp_path: Path):
        dest = tmp_path / ".cursor" / "factory-runs" / "_templates"
        dest.mkdir(parents=True)
        for src in TEMPLATES.iterdir():
            if src.is_file():
                (dest / src.name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

        result = _run(INIT_RUN, "--run-id", RUN_ID, "--request", "dummy slice", root=tmp_path)
        assert result.returncode == 0, result.stderr

        run_dir = tmp_path / ".cursor" / "factory-runs" / RUN_ID
        for name in REQUIRED_ARTIFACTS:
            assert (run_dir / name).is_file(), f"init_run did not create {name}"
        assert "dummy slice" in (run_dir / "user-request.md").read_text(encoding="utf-8")


class TestCheckGateCode:
    def test_code_phase_fails_when_spec_missing(self, tmp_path: Path):
        run_dir = _seed_run(tmp_path, confirm=True)
        (run_dir / "spec.md").unlink()

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "code", root=tmp_path)
        assert result.returncode == 2

    def test_code_phase_fails_when_acceptance_criteria_missing(self, tmp_path: Path):
        run_dir = _seed_run(tmp_path, confirm=True)
        (run_dir / "acceptance-criteria.md").unlink()

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "code", root=tmp_path)
        assert result.returncode == 2

    def test_code_phase_fails_when_plan_missing(self, tmp_path: Path):
        run_dir = _seed_run(tmp_path, confirm=True)
        (run_dir / "implementation-plan.md").unlink()

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "code", root=tmp_path)
        assert result.returncode == 2

    def test_code_phase_fails_when_validation_contract_missing(self, tmp_path: Path):
        run_dir = _seed_run(tmp_path, confirm=True)
        (run_dir / "validation-contract.md").unlink()

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "code", root=tmp_path)
        assert result.returncode == 2

    def test_code_phase_fails_without_human_confirm(self, tmp_path: Path):
        _seed_run(tmp_path, confirm=False)

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "code", root=tmp_path)
        assert result.returncode == 2

    def test_code_phase_passes_when_artifacts_and_confirm_exist(self, tmp_path: Path):
        _seed_run(tmp_path, confirm=True)

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "code", root=tmp_path)
        assert result.returncode == 0, result.stderr + result.stdout


class TestCheckGateLaterPhases:
    def test_review_phase_fails_without_implementation_log(self, tmp_path: Path):
        _seed_run(tmp_path, confirm=True)

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "review", root=tmp_path)
        assert result.returncode == 2

    def test_review_phase_passes_when_implementation_log_exists(self, tmp_path: Path):
        _seed_run(
            tmp_path,
            confirm=True,
            extra={"implementation-log.md": "# Implementation log\n\nDone.\n"},
        )

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "review", root=tmp_path)
        assert result.returncode == 0, result.stderr + result.stdout

    def test_validate_phase_fails_on_unanswered_must_fix(self, tmp_path: Path):
        _seed_run(
            tmp_path,
            confirm=True,
            extra={
                "implementation-log.md": "# Implementation log\n\nDone.\n",
                "review-report.md": "# Review\n\n## Must-fix\n\n- [ ] Tenant filter missing\n",
            },
        )

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "validate", root=tmp_path)
        assert result.returncode == 2

    def test_validate_phase_passes_when_must_fix_is_clear(self, tmp_path: Path):
        _seed_run(
            tmp_path,
            confirm=True,
            extra={
                "implementation-log.md": "# Implementation log\n\nDone.\n",
                "review-report.md": "# Review\n\n## Must-fix\n\nNone.\n",
            },
        )

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "validate", root=tmp_path)
        assert result.returncode == 0, result.stderr + result.stdout

    def test_handoff_phase_fails_until_verdict_pass(self, tmp_path: Path):
        _seed_run(
            tmp_path,
            confirm=True,
            extra={"validation-report.md": "# Validation\n\nVerdict: FAIL\n"},
        )

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "handoff", root=tmp_path)
        assert result.returncode == 2

    def test_handoff_phase_passes_when_verdict_is_pass(self, tmp_path: Path):
        _seed_run(
            tmp_path,
            confirm=True,
            extra={"validation-report.md": REPORT_ALL_GREEN},
        )

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "handoff", root=tmp_path)
        assert result.returncode == 0, result.stderr + result.stdout


class TestCheckGateContractCommands:
    """P0: a `yes` row must carry a runnable command, not a blank cell."""

    def test_code_phase_fails_when_required_row_has_blank_command(self, tmp_path: Path):
        contract = (
            "# Validation contract\n\n"
            "| Criterion ID | Evidence | Command | Required |\n"
            "| --- | --- | --- | --- |\n"
            "| AC-1 | focused pytest |  | yes |\n"
            "| LINT | ruff | ruff check app | yes |\n"
        )
        _seed_run(tmp_path, confirm=True, extra={"validation-contract.md": contract})

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "code", root=tmp_path)
        assert result.returncode == 2
        assert "AC-1" in result.stderr

    def test_code_phase_fails_when_contract_has_no_rows(self, tmp_path: Path):
        contract = "# Validation contract\n\nNo table here.\n"
        _seed_run(tmp_path, confirm=True, extra={"validation-contract.md": contract})

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "code", root=tmp_path)
        assert result.returncode == 2

    def test_code_phase_ignores_blank_command_on_conditional_row(self, tmp_path: Path):
        contract = (
            "# Validation contract\n\n"
            "| Criterion ID | Evidence | Command | Required |\n"
            "| --- | --- | --- | --- |\n"
            "| AC-1 | focused pytest | pytest -q | yes |\n"
            "| SSE | n/a |  | no |\n"
        )
        _seed_run(tmp_path, confirm=True, extra={"validation-contract.md": contract})

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "code", root=tmp_path)
        assert result.returncode == 0, result.stderr + result.stdout


class TestCheckGateHandoffEvidence:
    """P0/P1: PASS must carry a zero exit for every required contract ID."""

    def test_handoff_fails_when_required_exit_line_missing(self, tmp_path: Path):
        report = "# Validation report\n\nAC-1: exit=0\nDOCS: exit=0\nLINT: exit=0\n\nVerdict: PASS\n"
        _seed_run(tmp_path, confirm=True, extra={"validation-report.md": report})

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "handoff", root=tmp_path)
        assert result.returncode == 2
        assert "TENANT" in result.stderr

    def test_handoff_fails_when_exit_is_nonzero(self, tmp_path: Path):
        report = (
            "# Validation report\n\n"
            "AC-1: exit=0\nTENANT: exit=1\nDOCS: exit=0\nLINT: exit=0\n\n"
            "Verdict: PASS\n"
        )
        _seed_run(tmp_path, confirm=True, extra={"validation-report.md": report})

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "handoff", root=tmp_path)
        assert result.returncode == 2
        assert "TENANT" in result.stderr

    def test_handoff_passes_when_all_required_exits_zero(self, tmp_path: Path):
        _seed_run(tmp_path, confirm=True, extra={"validation-report.md": REPORT_ALL_GREEN})

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "handoff", root=tmp_path)
        assert result.returncode == 0, result.stderr + result.stdout

    def test_plan_phase_fails_without_user_request(self, tmp_path: Path):
        _seed_run(tmp_path, confirm=True)

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "plan", root=tmp_path)
        assert result.returncode == 2

    def test_plan_phase_passes_with_manifest_and_request(self, tmp_path: Path):
        _seed_run(
            tmp_path,
            confirm=True,
            extra={"user-request.md": "# User request\n\nDummy slice.\n"},
        )

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "plan", root=tmp_path)
        assert result.returncode == 0, result.stderr + result.stdout

    def test_unknown_phase_exits_nonzero(self, tmp_path: Path):
        _seed_run(tmp_path, confirm=True)

        result = _run(CHECK_GATE, "--run-id", RUN_ID, "--phase", "unknown", root=tmp_path)
        assert result.returncode != 0
