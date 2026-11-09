#!/usr/bin/env python3
"""Create a factory run folder from committed templates."""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

RUN_ID_RE = re.compile(r"^\d{8}-[a-z0-9][a-z0-9-]*$")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def init_run(root: Path, run_id: str, request: str) -> int:
    if RUN_ID_RE.match(run_id) is None:
        return _fail("run-id must be YYYYMMDD-slug (lowercase letters, digits, hyphens)")

    templates = root / ".cursor" / "factory-runs" / "_templates"
    dest = root / ".cursor" / "factory-runs" / run_id
    if not templates.is_dir():
        return _fail(f"templates missing: {templates}")
    if dest.exists():
        return _fail(f"run already exists: {dest}")

    dest.mkdir(parents=True)
    copied = 0
    for src in templates.iterdir():
        if src.is_file() and src.name.endswith(".md"):
            shutil.copy2(src, dest / src.name)
            copied += 1
    if copied == 0:
        dest.rmdir()
        return _fail(f"no markdown templates in {templates}")

    manifest = dest / "manifest.md"
    if manifest.is_file():
        text = manifest.read_text(encoding="utf-8")
        text = text.replace("<set by init_run>", run_id)
        manifest.write_text(text, encoding="utf-8")

    user_request = dest / "user-request.md"
    existing = user_request.read_text(encoding="utf-8") if user_request.is_file() else "# User request\n"
    if request:
        existing = existing.rstrip() + f"\n\n{request}\n"
    user_request.write_text(existing, encoding="utf-8")
    print(str(dest))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create a factory run folder from templates.")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--request", default="")
    parser.add_argument("--root", type=Path, default=_repo_root())
    args = parser.parse_args(argv)
    return init_run(args.root.resolve(), args.run_id, args.request)


if __name__ == "__main__":
    sys.exit(main())
