# Contexto CLI v0.1

`contexto` is a thin terminal client for Contexto's existing backend APIs. It does not reimplement retrieval or reasoning.

## Install

```bash
cd cli
python -m pip install -e .
```

## Use Contexto from an external harness

Use `contexto ask --json` when the caller needs Contexto to retrieve and reason over project evidence. Use [Model Context Protocol (MCP)](AIR_GAPPED_DEPLOYMENT.md) `search_knowledge` when the caller runs its own reasoning.

Set `CONTEXTO_BASE_URL`, `CONTEXTO_TENANT_ID` and `CONTEXTO_PROJECT_ID` in the calling process. Supply `CONTEXTO_API_KEY` through its secret store. Use a project-scoped key for unattended jobs. The checkout API listens on port `8100`; the daily instance uses `8000`.

Pass the incident by standard input and parse standard output only on exit code zero:

```bash
printf '%s\n' 'Settlement is stuck in PEND_ACK. What fixed similar incidents?' | contexto ask --json -m triage
```

Keep `citations` with the answer. Treat an uncited answer as a clarification or missing evidence, not a verified fix. The CLI does not ingest text. Use MCP `ingest_text` with a curator or admin key for that operation.

## Start the client

```bash
# Start backend quickly (from repo root)
bash backend/scripts/start_backend_local.sh --with-infra --install

contexto config set base_url http://127.0.0.1:8100
contexto login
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
- The CLI ignores `id:` lines and the `run_started` event. A `run_interrupted` or `error` frame exits with `API_ERROR` (2026-12-18).
- Ctrl+C after `run_started` sends `POST /api/chat/runs/{run_id}/cancel` (best effort, 5 s timeout) so the server stops the run and saves it as `interrupted`. If that call fails, the server stops the run after `CHAT_DISCONNECT_GRACE_SECONDS` (default 30) as `disconnect_timeout` ([ADR-0006](architecture/ADR-0006-chat-run-decoupled-from-response.md)). Tests: `cli/tests/test_ask.py` `test_ask_ctrl_c_*`.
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

## Final answers for automation (2026-12-14)

`cli/src/contexto_cli/main.py` now reads `done.answer` for `--json` and `--no-stream`. Previously, provisional tokens could replace the final answer after verification. Buffer these modes until `done`. Reject interrupted streams and empty final answers. Use accumulated tokens only when an older server omits the answer field from `done`. Interactive streaming still displays provisional text.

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
