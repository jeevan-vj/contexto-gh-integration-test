from __future__ import annotations

import respx
from httpx import Response
from typer.testing import CliRunner

from contexto_cli.config import AppConfig, ProfileConfig, save_config
from contexto_cli.main import app


runner = CliRunner()


@respx.mock
def test_doctor_maps_statuses_to_output():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", tenant_id=1, project_id=2)},
        )
    )
    respx.get("http://localhost:8000/api/local/health").mock(
        return_value=Response(
            200,
            json={
                "status": "warn",
                "checks": [
                    {"id": "database", "status": "ok", "title": "Database connectivity"},
                    {"id": "indexed_chunks", "status": "warn", "title": "Indexed chunks"},
                ],
            },
        )
    )
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    assert "overall: warn" in result.output
    assert "[ok] database" in result.output
    assert "[warn] indexed_chunks" in result.output


@respx.mock
def test_doctor_overall_fail_exits_1():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", tenant_id=1)},
        )
    )
    respx.get("http://localhost:8000/api/local/health").mock(
        return_value=Response(200, json={"status": "fail", "checks": []})
    )
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1


@respx.mock
def test_doctor_401_or_403_non_zero():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", tenant_id=1)},
        )
    )
    respx.get("http://localhost:8000/api/local/health").mock(return_value=Response(403, json={"detail": "Forbidden"}))
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code != 0
