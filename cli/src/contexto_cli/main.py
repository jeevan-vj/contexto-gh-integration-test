from __future__ import annotations

import json
import sys
from collections.abc import Iterator, Mapping

import httpx
import typer

from .config import (
    config_path,
    ensure_profile,
    load_config,
    redact_secret,
    resolve_runtime_settings,
    save_config,
)
from .exit_codes import API_ERROR, AUTH_ERROR, CHECK_FAILED, USAGE_ERROR
from .http import build_auth_header, create_client

app = typer.Typer(help="Contexto CLI", no_args_is_help=True)
config_app = typer.Typer(help="View and manage config")
use_app = typer.Typer(help="Switch active tenant/project values")
app.add_typer(config_app, name="config")
app.add_typer(use_app, name="use")


def _current_settings(profile: str | None = None) -> dict[str, str | int | None]:
    runtime = resolve_runtime_settings(profile_override=profile)
    auth_preview = ""
    if runtime.api_key:
        auth_preview = redact_secret(runtime.api_key)
    elif runtime.token:
        auth_preview = redact_secret(runtime.token)
    return {
        "base_url": runtime.base_url,
        "profile": runtime.profile_name,
        "tenant_id": runtime.tenant_id,
        "project_id": runtime.project_id,
        "auth_method": runtime.auth_method,
        "auth_preview": auth_preview,
    }


def _query_from_args_or_stdin(query: str | None) -> str:
    if query:
        return query.strip()
    if not sys.stdin.isatty():
        piped = sys.stdin.read().strip()
        if piped:
            return piped
    raise typer.BadParameter("Provide a query argument or pipe input to stdin.")


def _iter_sse_events(lines: Iterator[str]) -> Iterator[dict]:
    for line in lines:
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload:
            continue
        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            yield event


def _cancel_run(base_url: str, headers: Mapping[str, str], run_id: str) -> None:
    """Best effort: without this the server keeps the run going for its disconnect grace period."""
    try:
        with create_client(base_url=base_url) as client:
            client.post(f"/api/chat/runs/{run_id}/cancel", headers=dict(headers), timeout=5.0)
    except httpx.HTTPError:
        pass


def normalize_argv(argv: list[str]) -> list[str]:
    if not argv:
        return argv
    known_commands = {"ask", "login", "whoami", "context", "doctor", "projects", "config", "use"}
    if argv[0].startswith("-") or argv[0] in known_commands:
        return argv
    return ["ask", *argv]


def main() -> None:
    app(args=normalize_argv(sys.argv[1:]), prog_name="contexto")


@app.command("ask")
def ask_command(
    query: str | None = typer.Argument(None),
    mode: str | None = typer.Option(None, "--mode", "-m"),
    stream: bool = typer.Option(True, "--stream/--no-stream"),
    json_output: bool = typer.Option(False, "--json"),
    profile: str | None = typer.Option(None, "--profile", "-P"),
) -> None:
    resolved_query = _query_from_args_or_stdin(query)
    runtime = resolve_runtime_settings(profile_override=profile)
    headers = dict(build_auth_header(runtime))
    if not headers:
        typer.echo("No auth configured. Run `contexto login` or set CONTEXTO_API_KEY.", err=True)
        raise typer.Exit(code=USAGE_ERROR)

    body: dict[str, object] = {
        "message": resolved_query,
        "tenant_id": runtime.tenant_id,
        "agent_mode": mode or runtime.default_mode,
    }
    if runtime.project_id is not None:
        body["project_id"] = runtime.project_id

    answer_parts: list[str] = []
    final_answer: str | None = None
    citations: list[dict] = []
    mode_summary: dict | None = None
    resolved_mode = mode or runtime.default_mode
    run_id: str | None = None

    try:
        with create_client(base_url=runtime.base_url) as client:
            with client.stream("POST", "/api/chat", headers=headers, json=body) as response:
                if response.status_code != 200:
                    typer.echo(f"ask failed ({response.status_code})", err=True)
                    raise typer.Exit(code=API_ERROR)

                for event in _iter_sse_events(response.iter_lines()):
                    event_type = event.get("type")
                    payload = event.get("payload") or {}

                    if event_type == "run_started":
                        run_id = str(payload.get("run_id") or "") or None
                    elif event_type == "status":
                        if not json_output:
                            status_text = payload.get("message") or payload.get("detail") or payload.get("status")
                            if status_text:
                                typer.echo(f"status: {status_text}", err=True)
                    elif event_type == "token":
                        text = str(payload.get("text", ""))
                        if text:
                            answer_parts.append(text)
                            if stream and not json_output:
                                typer.echo(text, nl=False)
                    elif event_type == "citation":
                        if isinstance(payload, dict):
                            citations.append(payload)
                    elif event_type == "done":
                        if isinstance(payload, dict):
                            # Only older servers omit the final answer. Never revive a rejected draft.
                            value = payload.get("answer", "".join(answer_parts))
                            final_answer = value.strip() if isinstance(value, str) else ""
                            resolved_mode = str(payload.get("agent_mode") or resolved_mode)
                            raw_mode_summary = payload.get("mode_summary")
                            if isinstance(raw_mode_summary, dict):
                                mode_summary = raw_mode_summary
                    elif event_type == "error":
                        message = str(payload.get("message", "Stream failed"))
                        typer.echo(f"error: {message}", err=True)
                        raise typer.Exit(code=API_ERROR)
    except KeyboardInterrupt:
        if run_id:
            _cancel_run(runtime.base_url, headers, run_id)
        typer.echo("error: request cancelled", err=True)
        raise typer.Exit(code=API_ERROR)

    if final_answer is None or (not final_answer and (json_output or not stream)):
        typer.echo("error: stream ended without a final answer", err=True)
        raise typer.Exit(code=API_ERROR)

    if json_output:
        typer.echo(
            json.dumps(
                {
                    "answer": final_answer,
                    "citations": citations,
                    "agent_mode": resolved_mode,
                    "mode_summary": mode_summary,
                    "tenant_id": runtime.tenant_id,
                    "project_id": runtime.project_id,
                }
            )
        )
        return

    if stream and answer_parts:
        typer.echo("")
    else:
        typer.echo(final_answer)

    if citations:
        typer.echo("Sources:", err=True)
        for idx, citation in enumerate(citations, start=1):
            source_name = citation.get("source_name", "unknown")
            source_type = citation.get("source_type", "unknown")
            source_url = citation.get("source_url")
            suffix = f" {source_url}" if source_url else ""
            typer.echo(f"  [{idx}] {source_name} ({source_type}){suffix}", err=True)


@app.command()
def login(
    email: str | None = typer.Option(None, "--email"),
    password: str | None = typer.Option(None, "--password"),
    profile: str | None = typer.Option(None, "--profile", "-P"),
) -> None:
    resolved_email = email or typer.prompt("Email")
    resolved_password = password or typer.prompt("Password", hide_input=True)
    runtime = resolve_runtime_settings(profile_override=profile)
    cfg = load_config()
    profile_name = profile or cfg.active_profile
    profile_cfg = ensure_profile(cfg, profile_name)

    with create_client(base_url=runtime.base_url) as client:
        response = client.post(
            "/api/auth/login",
            json={"email": resolved_email, "password": resolved_password},
        )
    if response.status_code != 200:
        typer.echo(f"Login failed ({response.status_code})", err=True)
        raise typer.Exit(code=AUTH_ERROR)

    token = response.json().get("access_token")
    if not token:
        typer.echo("Login response missing access_token", err=True)
        raise typer.Exit(code=API_ERROR)

    profile_cfg.token = token
    save_config(cfg)
    typer.echo("Login successful")


@app.command()
def whoami(profile: str | None = typer.Option(None, "--profile", "-P")) -> None:
    runtime = resolve_runtime_settings(profile_override=profile)
    headers = dict(build_auth_header(runtime))
    if not headers:
        typer.echo("No auth configured. Run `contexto login` or set CONTEXTO_API_KEY.", err=True)
        raise typer.Exit(code=AUTH_ERROR)

    with create_client(base_url=runtime.base_url) as client:
        response = client.get("/api/auth/me", headers=headers)
    if response.status_code != 200:
        typer.echo(f"whoami failed ({response.status_code})", err=True)
        raise typer.Exit(code=AUTH_ERROR)

    payload = response.json()
    typer.echo(f"id: {payload.get('id')}")
    typer.echo(f"email: {payload.get('email')}")


@app.command()
def context(profile: str | None = typer.Option(None, "--profile", "-P")) -> None:
    values = _current_settings(profile)
    for key, value in values.items():
        typer.echo(f"{key}: {value}")


@app.command()
def doctor(profile: str | None = typer.Option(None, "--profile", "-P")) -> None:
    runtime = resolve_runtime_settings(profile_override=profile)
    headers = dict(build_auth_header(runtime))
    if not headers:
        typer.echo("No auth configured. Run `contexto login` or set CONTEXTO_API_KEY.", err=True)
        raise typer.Exit(code=AUTH_ERROR)

    params: dict[str, int] = {"tenant_id": runtime.tenant_id}
    if runtime.project_id is not None:
        params["project_id"] = runtime.project_id

    with create_client(base_url=runtime.base_url) as client:
        response = client.get("/api/local/health", headers=headers, params=params)
    if response.status_code != 200:
        typer.echo(f"doctor failed ({response.status_code})", err=True)
        raise typer.Exit(code=API_ERROR)

    payload = response.json()
    overall = str(payload.get("status", "unknown"))
    typer.echo(f"overall: {overall}")
    for check in payload.get("checks", []):
        check_id = check.get("id", "unknown")
        status = check.get("status", "unknown")
        title = check.get("title", "")
        typer.echo(f"[{status}] {check_id} - {title}")

    if overall == "fail":
        raise typer.Exit(code=CHECK_FAILED)


@app.command()
def projects(profile: str | None = typer.Option(None, "--profile", "-P")) -> None:
    runtime = resolve_runtime_settings(profile_override=profile)
    if not runtime.token:
        typer.echo("`contexto projects` requires JWT login. Run `contexto login`.", err=True)
        raise typer.Exit(code=1)

    headers = {"Authorization": f"Bearer {runtime.token}"}
    with create_client(base_url=runtime.base_url) as client:
        response = client.get(f"/api/tenants/{runtime.tenant_id}/projects", headers=headers)
    if response.status_code != 200:
        typer.echo(f"projects failed ({response.status_code})", err=True)
        raise typer.Exit(code=API_ERROR)

    projects_list = response.json()
    for project in projects_list:
        typer.echo(f"{project.get('id')}\t{project.get('name')}")


@config_app.command("show")
def config_show(profile: str | None = typer.Option(None, "--profile", "-P")) -> None:
    cfg = load_config()
    runtime = resolve_runtime_settings(profile_override=profile)
    selected = cfg.profiles.get(runtime.profile_name) or ensure_profile(cfg, runtime.profile_name)

    typer.echo(f"config_path: {config_path()}")
    typer.echo(f"base_url: {runtime.base_url}")
    typer.echo(f"active_profile: {runtime.profile_name}")
    typer.echo(f"tenant_id: {runtime.tenant_id}")
    typer.echo(f"project_id: {runtime.project_id}")
    typer.echo(f"default_mode: {selected.default_mode}")
    typer.echo(f"api_key: {redact_secret(runtime.api_key)}")
    typer.echo(f"token: {redact_secret(runtime.token)}")


@config_app.command("set")
def config_set(
    key: str = typer.Argument(..., help="One of base_url, api_key, token, tenant_id, project_id, default_mode"),
    value: str = typer.Argument(...),
    profile: str | None = typer.Option(None, "--profile", "-P"),
) -> None:
    cfg = load_config()
    profile_name = profile or cfg.active_profile
    profile_cfg = ensure_profile(cfg, profile_name)

    if key == "base_url":
        cfg.base_url = value
    elif key == "api_key":
        profile_cfg.api_key = value
    elif key == "token":
        profile_cfg.token = value
    elif key == "tenant_id":
        profile_cfg.tenant_id = int(value)
    elif key == "project_id":
        profile_cfg.project_id = int(value) if value else None
    elif key == "default_mode":
        profile_cfg.default_mode = value
    else:
        raise typer.BadParameter(f"Unsupported key: {key}")

    save_config(cfg)
    typer.echo("ok")


@use_app.command("tenant")
def use_tenant(
    tenant_id: int = typer.Argument(...),
    profile: str | None = typer.Option(None, "--profile", "-P"),
) -> None:
    cfg = load_config()
    profile_name = profile or cfg.active_profile
    profile_cfg = ensure_profile(cfg, profile_name)
    profile_cfg.tenant_id = tenant_id
    save_config(cfg)
    typer.echo(f"tenant_id={tenant_id}")


@use_app.command("project")
def use_project(
    project_id: int = typer.Argument(...),
    profile: str | None = typer.Option(None, "--profile", "-P"),
) -> None:
    cfg = load_config()
    profile_name = profile or cfg.active_profile
    profile_cfg = ensure_profile(cfg, profile_name)
    profile_cfg.project_id = project_id
    save_config(cfg)
    typer.echo(f"project_id={project_id}")
