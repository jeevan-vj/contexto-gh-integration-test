from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_config_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cfg_path = tmp_path / "config" / "config.toml"
    monkeypatch.setenv("CONTEXTO_CONFIG_PATH", str(cfg_path))
    for key in [
        "CONTEXTO_BASE_URL",
        "CONTEXTO_API_KEY",
        "CONTEXTO_TOKEN",
        "CONTEXTO_TENANT_ID",
        "CONTEXTO_PROJECT_ID",
        "CONTEXTO_PROFILE",
    ]:
        monkeypatch.delenv(key, raising=False)
    yield cfg_path
    if os.path.exists(cfg_path):
        os.remove(cfg_path)
