from __future__ import annotations

import respx
from httpx import Response
from typer.testing import CliRunner

from contexto_cli.config import AppConfig, ProfileConfig, save_config
from contexto_cli.main import app


runner = CliRunner()


@respx.mock
def test_projects_lists_names_and_ids():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(token="jwt_token", tenant_id=1)},
        )
    )
    respx.get("http://localhost:8000/api/tenants/1/projects").mock(
        return_value=Response(200, json=[{"id": 1, "name": "Payments"}, {"id": 2, "name": "Checkout"}])
    )
    result = runner.invoke(app, ["projects"])
    assert result.exit_code == 0
    assert "1\tPayments" in result.output
    assert "2\tCheckout" in result.output


def test_projects_without_jwt_exits_with_guidance():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", token="", tenant_id=1)},
        )
    )
    result = runner.invoke(app, ["projects"])
    assert result.exit_code == 1
    assert "requires JWT login" in result.output
