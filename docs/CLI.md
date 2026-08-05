# Contexto CLI v0.1

`contexto` is a thin terminal client for Contexto's existing backend APIs. It does not reimplement retrieval or reasoning.

## Install

```bash
cd cli
python -m pip install -e .
```

## Quick start

```bash
# Start backend quickly (from repo root)
bash backend/scripts/start_backend_local.sh --with-infra --install

contexto config set base_url http://localhost:8000
contexto config set api_key ctxo_your_key
contexto config set tenant_id 1
contexto config set project_id 2

contexto "why did checkout fail last night?"
contexto ask -m root_cause "payment timeout spikes"
contexto doctor
```

If you already have infra and env configured, use:

```bash
bash backend/scripts/start_backend_local.sh
```

## Command surface (v0.1)

- `contexto "query"`: positional default routes to `ask`
- `contexto ask [--mode|-m ...] [--stream|--no-stream] [--json]`
- `contexto login --email ... --password ...`
- `contexto whoami`
- `contexto context`
- `contexto projects`
- `contexto doctor`
- `contexto config show|set ...`
- `contexto use tenant <id>`
- `contexto use project <id>`

## Profiles and config

Default file: `~/.config/contexto/config.toml` (override with `CONTEXTO_CONFIG_PATH`).

Precedence:

1. CLI flags
2. Environment variables
3. Active profile in config
4. Built-in defaults

Environment overrides:

- `CONTEXTO_BASE_URL`
- `CONTEXTO_API_KEY`
- `CONTEXTO_TOKEN`
- `CONTEXTO_TENANT_ID`
- `CONTEXTO_PROJECT_ID`
- `CONTEXTO_PROFILE`

## Auth behavior

- `ask` and `doctor` accept either JWT (`contexto login`) or `ctxo_` API keys.
- `projects` requires JWT (`contexto login`) because it uses `/api/tenants/{id}/projects`.
- `whoami` uses `/api/auth/me` and is intended for JWT sessions.

## Output behavior

- `ask` streams answer tokens by default.
- `status` updates and source citations are printed alongside the answer in terminal output.
- `--json` emits one JSON object containing:
  - `answer`
  - `citations`
  - `agent_mode`
  - `mode_summary`
  - `tenant_id`
  - `project_id`

## Troubleshooting

- `doctor failed (401/403)`: verify key/token and tenant scope.
- `No auth configured`: run `contexto login` or set `CONTEXTO_API_KEY`.
- Empty or weak answers: check data ingestion for the tenant/project and run `contexto doctor`.

## Decision log entry (2026-08-06)

Impacted components:

- `backend/app/api/chat.py`
- `backend/app/api/openai_compat.py`
- `backend/app/api/local_health.py`
- `backend/tests/test_api_chat_api_key.py`
- `backend/tests/test_openai_compat.py`
- `backend/tests/test_local_health.py`
- `cli/`

Key decisions and rationale:

- Use `POST /api/chat` SSE as primary CLI ask transport to preserve native event contracts (`status`, `token`, `citation`, `done`, `error`).
- Keep CLI as a thin client over existing APIs to avoid split RAG logic and duplicated security policy.
- Extend `/v1/chat/completions` with optional `agent_mode` for headless OpenAI-compatible callers.
- Allow API-key auth on `/api/chat` and `/api/local/health` for non-interactive workflows.

Problems encountered and solutions:

- Root positional query routing conflicts with Typer subcommand parsing when done in callback. Fixed by normalizing argv in `main()` (`contexto "..."` becomes `contexto ask "..."`).
- Test runner root discovery pulled unrelated tests in workspace. Fixed by running CLI tests with explicit absolute paths.

Constraints and invariants to preserve:

- Tenant isolation must remain enforced for API-key and JWT callers.
- Do not print raw API keys or JWTs in CLI output.
- `projects` stays JWT-only unless backend contract explicitly changes.
