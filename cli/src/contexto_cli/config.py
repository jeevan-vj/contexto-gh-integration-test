from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tomllib
import tomli_w


@dataclass
class ProfileConfig:
    api_key: str = ""
    token: str = ""
    tenant_id: int = 1
    project_id: int | None = None
    default_mode: str = "pipeline"


@dataclass
class AppConfig:
    base_url: str = "http://localhost:8000"
    active_profile: str = "default"
    profiles: dict[str, ProfileConfig] = field(default_factory=lambda: {"default": ProfileConfig()})


@dataclass
class RuntimeSettings:
    base_url: str
    profile_name: str
    api_key: str
    token: str
    tenant_id: int
    project_id: int | None
    default_mode: str

    @property
    def auth_method(self) -> str:
        if self.api_key:
            return "api_key"
        if self.token:
            return "jwt"
        return "none"


@dataclass
class RuntimeOverrides:
    base_url: str | None = None
    api_key: str | None = None
    token: str | None = None
    tenant_id: int | None = None
    project_id: int | None = None
    default_mode: str | None = None


def _parse_int(value: str | None) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def config_path() -> Path:
    override = os.getenv("CONTEXTO_CONFIG_PATH")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "contexto" / "config.toml"


def _profile_from_dict(raw: dict[str, Any]) -> ProfileConfig:
    return ProfileConfig(
        api_key=str(raw.get("api_key", "")),
        token=str(raw.get("token", "")),
        tenant_id=int(raw.get("tenant_id", 1)),
        project_id=_parse_int(str(raw["project_id"])) if raw.get("project_id") not in (None, "") else None,
        default_mode=str(raw.get("default_mode", "pipeline")),
    )


def load_config(path: Path | None = None) -> AppConfig:
    target = path or config_path()
    if not target.exists():
        return AppConfig()

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    profiles_raw = data.get("profiles", {})
    profiles: dict[str, ProfileConfig] = {}
    for name, value in profiles_raw.items():
        if isinstance(value, dict):
            profiles[name] = _profile_from_dict(value)

    if not profiles:
        profiles = {"default": ProfileConfig()}

    active_profile = str(data.get("active_profile", "default"))
    if active_profile not in profiles:
        active_profile = next(iter(profiles.keys()))

    return AppConfig(
        base_url=str(data.get("base_url", "http://localhost:8000")),
        active_profile=active_profile,
        profiles=profiles,
    )


def _app_to_toml_dict(cfg: AppConfig) -> dict[str, Any]:
    profiles: dict[str, dict[str, Any]] = {}
    for name, profile in cfg.profiles.items():
        profiles[name] = {
            "api_key": profile.api_key,
            "token": profile.token,
            "tenant_id": profile.tenant_id,
            "project_id": profile.project_id if profile.project_id is not None else "",
            "default_mode": profile.default_mode,
        }
    return {
        "base_url": cfg.base_url,
        "active_profile": cfg.active_profile,
        "profiles": profiles,
    }


def save_config(cfg: AppConfig, path: Path | None = None) -> None:
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(tomli_w.dumps(_app_to_toml_dict(cfg)), encoding="utf-8")
    os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)


def ensure_profile(cfg: AppConfig, profile_name: str) -> ProfileConfig:
    profile = cfg.profiles.get(profile_name)
    if profile is None:
        profile = ProfileConfig()
        cfg.profiles[profile_name] = profile
    return profile


def resolve_runtime_settings(
    *,
    profile_override: str | None = None,
    overrides: RuntimeOverrides | None = None,
    path: Path | None = None,
) -> RuntimeSettings:
    cfg = load_config(path)
    env = os.environ
    overrides = overrides or RuntimeOverrides()

    profile_name = profile_override or env.get("CONTEXTO_PROFILE") or cfg.active_profile
    profile = ensure_profile(cfg, profile_name)

    base_url = overrides.base_url or env.get("CONTEXTO_BASE_URL") or cfg.base_url
    api_key = overrides.api_key or env.get("CONTEXTO_API_KEY") or profile.api_key
    token = overrides.token or env.get("CONTEXTO_TOKEN") or profile.token

    env_tenant = _parse_int(env.get("CONTEXTO_TENANT_ID"))
    env_project = _parse_int(env.get("CONTEXTO_PROJECT_ID"))

    tenant_id = overrides.tenant_id or env_tenant or profile.tenant_id
    project_id = (
        overrides.project_id
        if overrides.project_id is not None
        else (env_project if env_project is not None else profile.project_id)
    )
    default_mode = overrides.default_mode or env.get("CONTEXTO_DEFAULT_MODE") or profile.default_mode

    return RuntimeSettings(
        base_url=base_url,
        profile_name=profile_name,
        api_key=api_key,
        token=token,
        tenant_id=tenant_id,
        project_id=project_id,
        default_mode=default_mode,
    )


def redact_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"
