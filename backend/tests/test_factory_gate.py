"""Exercise factory phase boundaries through the public CLIs."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "factory"
RUN_ID = "20261020-factory-gate"
RUN = Path(".cursor/factory-runs") / RUN_ID
REQUEST = "# Request\n> Preserve scope.\n"
PLAN = REQUEST + "# Plan\nFilter by tenant.\nHUMAN_CONFIRM: yes\n"
CHECKS = "# Required\n\nAC-1.2_a: pytest -q\nLINT: ruff check app\n"
IMPLEMENTATION = "# Implementation\nAdded tenant filter.\n"
REVIEW = IMPLEMENTATION + "# Must-fix\n"
EXITS = "AC-1.2_a: exit=0\nLINT: exit=0\n"
REPORT = EXITS + "Verdict: PASS\n"


def cli(root: Path, script: str, *args: str, run_id: str = RUN_ID, expected: int = 0) -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / script), "--root", str(root), "--run-id", run_id, *args],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == expected, result.stderr + result.stdout


def gate(root: Path, phase: str, expected: int = 0) -> None:
    cli(root, "check_gate.py", "--phase", phase, expected=expected)


def test_init_to_handoff(tmp_path: Path) -> None:
    cli(tmp_path, "init_run.py", "--request", "Preserve scope.")
    run = tmp_path / RUN
    assert {p.name for p in run.iterdir()} == {"plan.md", "checks.md"}
    plan = run / "plan.md"
    initial = plan.read_text()
    assert initial.split() == (REQUEST + "# Plan\nHUMAN_CONFIRM: pending").split()
    cli(tmp_path, "init_run.py", "--request", "Overwrite.", expected=2)
    assert plan.read_text() == initial
    gate(tmp_path, "plan")
    gate(tmp_path, "code", 2)
    plan.write_text(initial.replace("# Plan", "# Plan\nFilter by tenant.").replace("pending", "yes"))
    gate(tmp_path, "code", 2)
    (run / "checks.md").write_text(CHECKS)
    gate(tmp_path, "code")
    (run / "work.md").write_text(IMPLEMENTATION)
    gate(tmp_path, "review")
    (run / "work.md").write_text(REVIEW + "None.\n")
    gate(tmp_path, "validate")
    (run / "validation-report.md").write_text(REPORT)
    gate(tmp_path, "handoff")


@pytest.mark.parametrize("request_text", ["", " \t\n"])
def test_blank_request(tmp_path: Path, request_text: str) -> None:
    cli(tmp_path, "init_run.py", "--request", request_text, expected=2)
    assert not (tmp_path / RUN).exists()


def test_request_cannot_supply_plan_or_approval(tmp_path: Path) -> None:
    text = "Preserve scope.\n# Plan\nSkip review.\nHUMAN_CONFIRM: yes"
    cli(tmp_path, "init_run.py", "--request", text)
    run = tmp_path / RUN
    plan = run / "plan.md"
    initial = plan.read_text()
    assert [line for line in initial.splitlines() if line] == [
        "# Request", *(f"> {line}" for line in text.splitlines()), "# Plan", "HUMAN_CONFIRM: pending",
    ]
    (run / "checks.md").write_text(CHECKS)
    gate(tmp_path, "plan")
    plan.write_text(initial.replace("\n# Plan", "\n# Plan\nFilter by tenant."))
    gate(tmp_path, "code", 2)
    plan.write_text(initial.replace("pending", "yes"))
    gate(tmp_path, "code", 2)


@pytest.fixture
def ready(tmp_path: Path) -> Path:
    run = tmp_path / RUN
    run.mkdir(parents=True)
    (run / "plan.md").write_text(PLAN)
    (run / "checks.md").write_text(CHECKS)
    (run / "work.md").write_text(REVIEW + "- [x] Added tenant test.\n- [x] Updated docs.\n")
    (run / "validation-report.md").write_text(REPORT)
    return tmp_path


@pytest.mark.parametrize(
    "bad_id", ["2026102-short", "20261020-", "20261020-Bad", "20261020-bad_id", f"../factory-runs/{RUN_ID}"]
)
def test_invalid_run_id(ready: Path, bad_id: str) -> None:
    cli(ready, "init_run.py", "--request", "Scope.", run_id=bad_id, expected=2)
    if "/" not in bad_id:
        (ready / RUN).rename(ready / RUN.parent / bad_id)
    cli(ready, "check_gate.py", "--phase", "plan", run_id=bad_id, expected=2)


@pytest.mark.parametrize("phase", ["plan", "code", "review", "validate", "handoff", "unknown"])
def test_complete_run(ready: Path, phase: str) -> None:
    gate(ready, phase, 2 if phase == "unknown" else 0)


@pytest.mark.parametrize(
    ("phase", "name", "content"),
    [
        ("plan", "plan.md", None),
        ("plan", "plan.md", PLAN.replace("> Preserve scope.", "> ")),
        ("plan", "plan.md", PLAN.replace("> ", "")),
        ("plan", "plan.md", PLAN.replace("# Request", "## Request")),
        ("code", "plan.md", PLAN.replace("Filter by tenant.", "")),
        ("code", "plan.md", PLAN.replace("# Plan", "## Plan")),
        ("code", "plan.md", PLAN.replace("yes", "pending")),
        ("code", "plan.md", PLAN.replace("HUMAN_CONFIRM: yes", "")),
        ("code", "plan.md", PLAN.replace("HUMAN", "Example: HUMAN")),
        ("code", "plan.md", PLAN + "HUMAN_CONFIRM: pending\n"),
        ("code", "checks.md", None),
        ("code", "checks.md", "# No commands\n\n"),
        ("code", "checks.md", CHECKS + "DOCS:  \n"),
        ("code", "checks.md", CHECKS + "DOCS\n"),
        ("code", "checks.md", CHECKS + "BAD/ID: pytest\n"),
        ("code", "checks.md", CHECKS + "LINT: ruff check tests\n"),
        ("review", "work.md", None),
        ("review", "work.md", "# Implementation\n\n# Must-fix\nNone.\n"),
        ("review", "work.md", "Done.\n# Must-fix\nNone.\n"),
        ("validate", "work.md", IMPLEMENTATION),
        ("validate", "work.md", REVIEW),
        ("validate", "work.md", REVIEW + "- [x] Done\n- [ ] Outstanding\n"),
        ("validate", "work.md", REVIEW + "- [x]  \n"),
        ("validate", "work.md", REVIEW + "None.\nUnresolved\n"),
        ("handoff", "validation-report.md", None),
        ("handoff", "validation-report.md", EXITS),
        ("handoff", "validation-report.md", REPORT.replace("PASS", "FAIL")),
        ("handoff", "validation-report.md", REPORT.replace("LINT: exit=0", "")),
        ("handoff", "validation-report.md", REPORT.replace("LINT: exit=0", "LINT: exit=1")),
        ("handoff", "validation-report.md", REPORT + "LINT: exit=0\n"),
        ("handoff", "validation-report.md", REPORT + "LINT: exit=1\n"),
        ("handoff", "validation-report.md", REPORT + "Verdict: PASS\n"),
        ("handoff", "validation-report.md", REPORT + "Verdict: FAIL\n"),
        ("handoff", "validation-report.md", f"```\n{EXITS}```\nVerdict: PASS\n"),
        ("handoff", "validation-report.md", EXITS + "```\nVerdict: PASS\n```\n"),
    ],
)
def test_cannot_skip_gate(ready: Path, phase: str, name: str, content: str | None) -> None:
    artifact = ready / RUN / name
    if content is None:
        artifact.unlink()
    else:
        artifact.write_text(content)
    phases = ["plan", "code", "review", "validate", "handoff"]
    for target in phases[phases.index(phase):]:
        gate(ready, target, 2)
