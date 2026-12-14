"""Static-analysis contracts: ruff and import-linter config must keep rejecting known failure modes."""

import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.timeutil import utc_now_naive

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _ruff_stdin(filename: str, source: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", "--stdin-filename", filename, "-"],
        input=source,
        capture_output=True,
        text=True,
        cwd=BACKEND_DIR,
    )


@pytest.mark.parametrize(
    "source",
    [
        "from qdrant_client import QdrantClient\n",
        "from qdrant_client.models import PointStruct\n",
        "import qdrant_client\n",
    ],
)
def test_qdrant_client_import_rejected_outside_vectordb(source: str) -> None:
    result = _ruff_stdin("app/agents/new_module.py", source)

    assert result.returncode == 1
    assert "TID251" in result.stdout
    assert "app.vectordb" in result.stdout


def test_qdrant_client_import_allowed_in_vectordb() -> None:
    result = _ruff_stdin("app/vectordb/new_module.py", "from qdrant_client import QdrantClient\n\nQdrantClient\n")

    assert result.returncode == 0, result.stdout


def test_datetime_utcnow_rejected_with_helper_hint() -> None:
    source = "from datetime import datetime\n\nNOW = datetime.utcnow()\n"
    result = _ruff_stdin("app/connectors/new_module.py", source)

    assert result.returncode == 1
    assert "utc_now_naive" in result.stdout


def test_naive_strptime_rejected() -> None:
    source = 'from datetime import datetime\n\nWHEN = datetime.strptime("2026-01-01", "%Y-%m-%d")\n'
    result = _ruff_stdin("app/connectors/new_module.py", source)

    assert result.returncode == 1
    assert "DTZ007" in result.stdout


def test_inline_import_rejected() -> None:
    source = "def load() -> object:\n    import json\n\n    return json\n"
    result = _ruff_stdin("app/agents/new_module.py", source)

    assert result.returncode == 1
    assert "PLC0415" in result.stdout


def test_backend_passes_ruff() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", "app", "tests"],
        capture_output=True,
        text=True,
        cwd=BACKEND_DIR,
    )

    assert result.returncode == 0, result.stdout


def test_backend_passes_import_contracts() -> None:
    result = subprocess.run(
        [str(Path(sys.executable).parent / "lint-imports"), "--no-cache"],
        capture_output=True,
        text=True,
        cwd=BACKEND_DIR,
    )

    assert result.returncode == 0, result.stdout


def test_utc_now_naive_is_naive_utc() -> None:
    now = utc_now_naive()

    assert now.tzinfo is None
    assert abs(datetime.now(UTC).replace(tzinfo=None) - now) < timedelta(seconds=5)
