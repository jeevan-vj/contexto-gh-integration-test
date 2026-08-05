from __future__ import annotations

import respx
from httpx import Response
from typer.testing import CliRunner

from contexto_cli.config import AppConfig, ProfileConfig, load_config, save_config
from contexto_cli.main import app


runner = CliRunner()


@respx.mock
def test_login_success_persists_token():
    cfg = AppConfig(
        base_url="http://localhost:8000",
        active_profile="default",
        profiles={"default": ProfileConfig()},
    )
    save_config(cfg)

    respx.post("http://localhost:8000/api/auth/login").mock(
        return_value=Response(
            200,
            json={"access_token": "jwt_new_token", "token_type": "bearer"},
        )
    )

    result = runner.invoke(
        app,
        ["login", "--email", "test@example.com", "--password", "password123"],
    )
    assert result.exit_code == 0
    loaded = load_config()
    assert loaded.profiles["default"].token == "jwt_new_token"


@respx.mock
def test_login_401_exits_non_zero_without_token_write():
    cfg = AppConfig(
        base_url="http://localhost:8000",
        active_profile="default",
        profiles={"default": ProfileConfig(token="jwt_existing")},
    )
    save_config(cfg)

    respx.post("http://localhost:8000/api/auth/login").mock(return_value=Response(401, json={"detail": "Invalid"}))

    result = runner.invoke(
        app,
        ["login", "--email", "test@example.com", "--password", "wrong"],
    )
    assert result.exit_code != 0
    loaded = load_config()
    assert loaded.profiles["default"].token == "jwt_existing"


@respx.mock
def test_whoami_prints_email():
    cfg = AppConfig(
        base_url="http://localhost:8000",
        active_profile="default",
        profiles={"default": ProfileConfig(token="jwt_abc")},
    )
    save_config(cfg)

    respx.get("http://localhost:8000/api/auth/me").mock(
        return_value=Response(200, json={"id": 7, "email": "test@example.com"})
    )

    result = runner.invoke(app, ["whoami"])
    assert result.exit_code == 0
    assert "test@example.com" in result.stdout


def test_use_tenant_and_project_updates_profile():
    cfg = AppConfig(
        base_url="http://localhost:8000",
        active_profile="default",
        profiles={"default": ProfileConfig(tenant_id=1, project_id=2)},
    )
    save_config(cfg)

    tenant_result = runner.invoke(app, ["use", "tenant", "42"])
    project_result = runner.invoke(app, ["use", "project", "99"])

    assert tenant_result.exit_code == 0
    assert project_result.exit_code == 0

    loaded = load_config()
    assert loaded.profiles["default"].tenant_id == 42
    assert loaded.profiles["default"].project_id == 99


def test_context_redacts_auth_output():
    cfg = AppConfig(
        base_url="http://localhost:8000",
        active_profile="default",
        profiles={
            "default": ProfileConfig(
                api_key="ctxo_1234567890abcdef",
                token="jwt_1234567890abcdef",
                tenant_id=1,
                project_id=2,
            )
        },
    )
    save_config(cfg)

    result = runner.invoke(app, ["context"])
    assert result.exit_code == 0
    assert "ctxo_1234567890abcdef" not in result.stdout
    assert "jwt_1234567890abcdef" not in result.stdout
