#!/usr/bin/env python3
"""Deterministic factory phase gates. Exit 0 proceeds. Exit 2 stops the supervisor."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PHASES = ("plan", "code", "review", "validate", "handoff")
CODE_FILES = (
    "spec.md",
    "acceptance-criteria.md",
    "implementation-plan.md",
    "validation-contract.md",
)
CONFIRM_RE = re.compile(r"^HUMAN_CONFIRM:\s*yes\s*$", re.MULTILINE | re.IGNORECASE)
MUST_FIX_HEADING_RE = re.compile(r"(?im)^##\s+Must-fix\s*$")
NEXT_HEADING_RE = re.compile(r"(?m)^##\s+")
UNCHECKED_RE = re.compile(r"^\s*-\s*\[\s*\]", re.MULTILINE)
VERDICT_PASS_RE = re.compile(r"^Verdict:\s*PASS\s*$", re.MULTILINE)
REQUIRED_CELL_RE = re.compile(r"^(yes|y|true|required)$", re.IGNORECASE)
TABLE_SEP_RE = re.compile(r"^[\s|:-]+$")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _run_dir(root: Path, run_id: str) -> Path:
    return root / ".cursor" / "factory-runs" / run_id


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _require_file(path: Path) -> str | None:
    if not path.is_file():
        return f"missing {path.name}"
    if not path.read_text(encoding="utf-8").strip():
        return f"empty {path.name}"
    return None


def _must_fix_section(text: str) -> str | None:
    match = MUST_FIX_HEADING_RE.search(text)
    if match is None:
        return None
    start = match.end()
    nxt = NEXT_HEADING_RE.search(text, start)
    end = nxt.start() if nxt else len(text)
    return text[start:end]


def _has_unanswered_must_fix(text: str) -> bool:
    section = _must_fix_section(text)
    if section is None:
        return True
    return UNCHECKED_RE.search(section) is not None


def _parse_contract_rows(text: str) -> list[tuple[str, str, bool]]:
    """Return (criterion_id, command, required) for each data row of the table.

    Reads a GitHub-flavored markdown table with a header that names
    `Criterion ID`, `Command`, and `Required`. Column order is resolved from the
    header, so reordering columns does not break parsing. Non-table lines, the
    header, and the `---` separator are ignored.
    """
    header: dict[str, int] | None = None
    rows: list[tuple[str, str, bool]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        if TABLE_SEP_RE.match(stripped):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        lowered = [c.lower() for c in cells]
        if header is None:
            if "criterion id" in lowered and "command" in lowered and "required" in lowered:
                header = {name: idx for idx, name in enumerate(lowered)}
            continue
        id_idx = header["criterion id"]
        cmd_idx = header["command"]
        req_idx = header["required"]
        if max(id_idx, cmd_idx, req_idx) >= len(cells):
            continue
        criterion_id = cells[id_idx]
        if not criterion_id:
            continue
        command = cells[cmd_idx]
        required = REQUIRED_CELL_RE.match(cells[req_idx]) is not None
        rows.append((criterion_id, command, required))
    return rows


def _required_contract_ids(contract_text: str) -> list[str]:
    return [cid for cid, _cmd, required in _parse_contract_rows(contract_text) if required]


def _check_plan(run_dir: Path) -> int:
    for name in ("manifest.md", "user-request.md"):
        error = _require_file(run_dir / name)
        if error:
            return _fail(error)
    return 0


def _check_code(run_dir: Path) -> int:
    for name in CODE_FILES:
        error = _require_file(run_dir / name)
        if error:
            return _fail(error)
    manifest_path = run_dir / "manifest.md"
    if _require_file(manifest_path):
        return _fail("missing or empty manifest.md")
    if CONFIRM_RE.search(_read(manifest_path)) is None:
        return _fail("HUMAN_CONFIRM not recorded in manifest.md")
    rows = _parse_contract_rows(_read(run_dir / "validation-contract.md"))
    if not rows:
        return _fail("validation-contract.md has no criterion rows")
    missing = [cid for cid, command, required in rows if required and not command]
    if missing:
        return _fail(
            "validation-contract.md required rows missing a command: " + ", ".join(missing)
        )
    return 0


def _check_review(run_dir: Path) -> int:
    error = _require_file(run_dir / "implementation-log.md")
    if error:
        return _fail(error)
    return 0


def _check_validate(run_dir: Path) -> int:
    report = run_dir / "review-report.md"
    error = _require_file(report)
    if error:
        return _fail(error)
    if _has_unanswered_must_fix(_read(report)):
        return _fail("review-report.md has unanswered must-fix items")
    return 0


def _check_handoff(run_dir: Path) -> int:
    report = run_dir / "validation-report.md"
    error = _require_file(report)
    if error:
        return _fail(error)
    report_text = _read(report)
    if VERDICT_PASS_RE.search(report_text) is None:
        return _fail("validation-report.md does not contain Verdict: PASS")
    contract = run_dir / "validation-contract.md"
    contract_error = _require_file(contract)
    if contract_error:
        return _fail(contract_error)
    for cid in _required_contract_ids(_read(contract)):
        exit_re = re.compile(rf"(?m)^{re.escape(cid)}\s*:\s*exit\s*=\s*(\d+)\s*$")
        match = exit_re.search(report_text)
        if match is None:
            return _fail(f"validation-report.md missing exit line for required criterion {cid}")
        if match.group(1) != "0":
            return _fail(f"validation-report.md reports non-zero exit for criterion {cid}")
    return 0


def check_gate(root: Path, run_id: str, phase: str) -> int:
    run_dir = _run_dir(root, run_id)
    if not run_dir.is_dir():
        return _fail(f"run folder missing: {run_dir}")
    checkers = {
        "plan": _check_plan,
        "code": _check_code,
        "review": _check_review,
        "validate": _check_validate,
        "handoff": _check_handoff,
    }
    return checkers[phase](run_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Factory phase gate. Exit 2 means stop.")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--phase", required=True, choices=PHASES)
    parser.add_argument("--root", type=Path, default=_repo_root())
    args = parser.parse_args(argv)
    return check_gate(args.root.resolve(), args.run_id, args.phase)


if __name__ == "__main__":
    sys.exit(main())
