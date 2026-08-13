"""Path containment helpers for local storage and zip extraction (STAB-006)."""

from __future__ import annotations

import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath


class UnsafePathError(ValueError):
    """Raised when a user-controlled path escapes its allowed root."""


def _has_parent_or_absolute_segments(relative: str) -> bool:
    """Return True if *relative* is absolute or contains ``..`` segments."""
    if not relative or relative.strip() == "":
        return True

    # Reject NUL and alternate separators that can confuse joiners.
    if "\x00" in relative:
        return True

    posix = PurePosixPath(relative.replace("\\", "/"))
    windows = PureWindowsPath(relative)

    if posix.is_absolute() or windows.is_absolute():
        return True

    # Drive-like prefixes without being Path.is_absolute on POSIX (e.g. "C:foo").
    if len(relative) >= 2 and relative[1] == ":" and relative[0].isalpha():
        return True

    for part in posix.parts:
        if part in ("..",):
            return True
    return False


def sanitize_storage_relative_path(filename: str) -> str:
    """
    Normalize a storage-relative filename and reject traversal / absolute paths.

    Allows nested relative paths such as ``docs/guide.pdf``.
    """
    # Collapse to forward-slash relative form for stable URLs and joins.
    normalized = filename.replace("\\", "/").strip()
    while "//" in normalized:
        normalized = normalized.replace("//", "/")
    normalized = normalized.lstrip("/")

    if _has_parent_or_absolute_segments(normalized) or _has_parent_or_absolute_segments(filename):
        raise UnsafePathError(f"Unsafe document path: {filename!r}")

    # Re-check after PurePosixPath normalization (drops redundant dots).
    cleaned = str(PurePosixPath(normalized))
    if cleaned in ("", ".", "..") or _has_parent_or_absolute_segments(cleaned):
        raise UnsafePathError(f"Unsafe document path: {filename!r}")

    return cleaned


def resolve_under_root(root: Path, relative: str) -> Path:
    """
    Resolve ``root / relative`` and ensure the result stays under ``root``.

    Raises:
        UnsafePathError: if the path escapes ``root`` or is otherwise unsafe.
    """
    safe_relative = sanitize_storage_relative_path(relative)
    root_resolved = root.resolve()
    candidate = (root_resolved / safe_relative).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise UnsafePathError(f"Path escapes storage root: {relative!r}")
    return candidate


def assert_zip_member_safe(member_name: str, extract_root: Path) -> None:
    """Raise UnsafePathError if a zip member would extract outside *extract_root*."""
    name = member_name.replace("\\", "/")
    if not name or name.endswith("/"):
        # Directory entries: still reject traversal in the directory path.
        name = name.rstrip("/")
        if not name:
            return

    if _has_parent_or_absolute_segments(name) or name.startswith("/"):
        raise UnsafePathError(f"Unsafe zip member path: {member_name!r}")

    root_resolved = extract_root.resolve()
    # Zip members are always treated as relative to extract_root.
    candidate = (root_resolved / name).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise UnsafePathError(f"Zip member escapes extract root: {member_name!r}")


def safe_extractall(zf: zipfile.ZipFile, extract_dir: Path | str) -> None:
    """
    Extract a zip archive only after validating every member stays under *extract_dir*.

    Raises:
        UnsafePathError: on absolute paths or parent-directory traversal (zip slip).
    """
    extract_root = Path(extract_dir)
    extract_root.mkdir(parents=True, exist_ok=True)
    for info in zf.infolist():
        assert_zip_member_safe(info.filename, extract_root)
    zf.extractall(extract_root)
