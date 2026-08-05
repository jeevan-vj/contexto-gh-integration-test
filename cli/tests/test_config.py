from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from contexto_cli.config import AppConfig, ProfileConfig, resolve_runtime_settings, save_config
from contexto_cli.main import app


runner = CliRunner()


def test_env_overrides_profile_values(monkeypatch):
    cfg = AppConfig(
        base_url="http://profile-url:8000",
        active_profile="default",
        profiles={
            "default": ProfileConfig(
                api_key="ctxo_profile",
                token="jwt_profile",
                tenant_id=1,
                project_id=2,
                default_mode="pipeline",
            )
        },
    )
    save_config(cfg)

    monkeypatch.setenv("CONTEXTO_BASE_URL", "http://env-url:8000")
    monkeypatch.setenv("CONTEXTO_API_KEY", "ctxo_env")
    monkeypatch.setenv("CONTEXTO_TENANT_ID", "11")
    monkeypatch.setenv("CONTEXTO_PROJECT_ID", "12")

    runtime = resolve_runtime_settings()
    assert runtime.base_url == "http://env-url:8000"
    assert runtime.api_key == "ctxo_env"
    assert runtime.tenant_id == 11
    assert runtime.project_id == 12


def test_profile_option_selects_profile():
    cfg = AppConfig(
        base_url="http://localhost:8000",
        active_profile="default",
        profiles={
            "default": ProfileConfig(api_key="ctxo_default", tenant_id=1, project_id=2),
            "acme": ProfileConfig(api_key="ctxo_acme", tenant_id=5, project_id=6),
        },
    )
    save_config(cfg)

    runtime = resolve_runtime_settings(profile_override="acme")
    assert runtime.profile_name == "acme"
    assert runtime.api_key == "ctxo_acme"
    assert runtime.tenant_id == 5
    assert runtime.project_id == 6


def test_missing_config_does_not_break_help(isolate_config_path: Path):
    assert not isolate_config_path.exists()
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "Contexto CLI" in result.stdout


def test_config_show_redacts_secrets():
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

    result = runner.invoke(app, ["config", "show"])
    assert result.exit_code == 0
    assert "ctxo_1234567890abcdef" not in result.stdout
    assert "jwt_1234567890abcdef" not in result.stdout
    assert "ctxo...cdef" in result.stdout
    assert "jwt_...cdef" in result.stdout


def test_help_shows_expected_commands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "ask" in result.stdout
    assert "login" in result.stdout
    assert "doctor" in result.stdout
    assert "projects" in result.stdout
