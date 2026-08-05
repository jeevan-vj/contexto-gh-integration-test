# Bootstrap Contexto Backend

Bootstrap and start the local backend using the utility script, then report status clearly.

## Default behavior

1. Run from repository root:
   - `bash backend/scripts/start_backend_local.sh --with-infra --install`
2. Wait until backend is reachable on `http://127.0.0.1:8000/docs`.
3. Return:
   - whether backend is up/down
   - which command was used
   - any blocking errors and the exact failing step

## Optional quick mode

If the user explicitly asks for quick start or says infra is already running, use:

- `bash backend/scripts/start_backend_local.sh`

## Optional auth-disabled mode

If the user explicitly asks to skip auth for local smoke checks, use:

- `bash backend/scripts/start_backend_local.sh --auth-disabled`

## Post-start smoke checks

If startup succeeds, run:

1. `curl -sS http://127.0.0.1:8000/docs >/dev/null && echo backend_up`
2. If CLI is configured, suggest:
   - `contexto doctor`
   - `contexto ask --no-stream "What is Contexto?"`
