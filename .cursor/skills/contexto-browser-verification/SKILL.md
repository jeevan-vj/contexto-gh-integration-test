---
name: contexto-browser-verification
description: >-
  Verifies Contexto end to end through the real UI on the dev stack (:3100 frontend,
  :8100 API) with Chrome DevTools MCP: seeds a throwaway workspace and GitHub connector,
  drives sync, sync history, cited chat and disconnect in the browser, and asserts the
  backend state (Qdrant points, DB rows) after each step. Use when verifying a
  connector, chat, citation or delete change in the browser, when the user asks for a
  browser, UI or end-to-end test, or before claiming a user-facing slice is done.
---

# Contexto browser verification

A browser pass proves the UI and the backend agree. Every UI step has a backend assertion, because a page that says "Disconnected" proves nothing about Qdrant.

Run the scripted check first. It derives expectations from the GitHub API and runs 39 checks. The browser pass covers what the script cannot see: copy, buttons, dialogs, progress, sources and rendering.

```bash
DEV=.cursor/skills/contexto-browser-verification/scripts/dev-env.sh
GITHUB_E2E_TOKEN="$(gh auth token)" bash $DEV python scripts/e2e_connector_github.py --worker-log /tmp/contexto-dev-worker.log
```

## What this does not prove

- **Auth and tenant isolation.** `backend/.env` sets `AUTH_DISABLED=true`, so the dev API treats every caller as admin of every tenant (`_get_dev_user` in `app/api/deps.py`). The workspace picker lists all tenants. Isolation is covered by the scripted check and `backend/scripts/e2e_enterprise_msp.py`, not here.
- **OAuth connector creation.** No GitHub OAuth app exists on dev, so the instance is seeded with a stored token instead of created through the wizard.

## Safety rules

- Only :3100, :8100, Postgres 5433, Qdrant 6334 and Redis 6380. Never :3000, :8000, 5432, 6333 or 6379.
- Run every backend command through `scripts/dev-env.sh`. `backend/.env` points at the production ports. `e2e_ui_fixture.py` refuses to run unless the dev ports are set.
- Pass the GitHub token only as `GITHUB_E2E_TOKEN="$(gh auth token)"`. Never print it, screenshot it or write it to a file.
- Do not touch production workers (broker port 6379, `python -m celery` under `~/.contexto/prod`).

## Preflight

```
- [ ] curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8100/health   -> 200
- [ ] curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:3100          -> 200 or 307
- [ ] bash $DEV alembic current  matches  bash $DEV alembic heads
- [ ] a dev worker and beat are running (see below)
```

Find dev Celery processes by their broker port. `ps eww` shows the environment of your own processes:

```bash
for p in $(pgrep -f "celery -A app.celery_app"); do echo "$p $(ps eww -o command= -p $p | rg -o 'CELERY_BROKER_URL=[^ ]*' | head -1)"; done
# redis://127.0.0.1:6380 is dev. 6379 is production: leave it alone.
```

If no dev worker or beat runs, start each as a long-lived background shell (`block_until_ms: 0`). With `nohup ... &` they die when the shell call returns. Restart the worker after changing backend code, because Celery does not reload.

```bash
bash $DEV celery -A app.celery_app worker -l info 2>&1 | tee /tmp/contexto-dev-worker.log
bash $DEV celery -A app.celery_app beat -l info --schedule /tmp/contexto-dev-celerybeat-schedule 2>&1 | tee /tmp/contexto-dev-beat.log
```

## Run

Browser tools live in the `plugin-devtools-for-agents-chrome-devtools` namespace. Save screenshots as `/tmp/contexto-ui-e2e/NN-step.png`.

Fixture commands print one JSON line each. Agent shells are zsh, which does not word-split `$VAR`, so define a function instead of storing the command in a variable:

```bash
fx() { bash .cursor/skills/contexto-browser-verification/scripts/dev-env.sh python -m scripts.e2e_ui_fixture "$@" 2>/dev/null; }
GITHUB_E2E_TOKEN="$(gh auth token)" fx seed   # {"tenant_id", "project_id", "instance_id", "workspace", "project", "repo"}
fx activate INSTANCE_ID
fx count TENANT_ID PROJECT_ID                 # {"qdrant_points", "connector_instances", "sync_logs", "chat_sessions"}
fx cleanup TENANT_ID PROJECT_ID               # {"removed": true}
```

If a command prints nothing, rerun it without `2>/dev/null` to see the error.

Copy this checklist and record the actual value next to each step:

```
- [ ] 1  seed                 -> JSON with ids; count shows 0 points, 1 instance
- [ ] 2  login + workspace    -> picker shows seeded workspace, project "github-e2e"
- [ ] 3  connected tab        -> instance paused, 1 repo, "Never synced", Sync disabled
- [ ] 4  settings wizard      -> GitHub wizard, seeded repo preselected
- [ ] 5  sync                 -> progress text, Stop button, Disconnect disabled
- [ ] 6  sync finished        -> "Last sync" a few seconds or minutes ago (not hours)
- [ ] 7  sync history         -> "Full completed, N items indexed, 0 failures"
- [ ] 8  backend after sync   -> count: qdrant_points > 0, sync_logs 1
- [ ] 9  chat                 -> answer grounded in the repo README, Sources link to github.com/<repo>
- [ ] 10 disconnect dialog    -> confirm text says content will be removed and no longer cited
- [ ] 11 backend after delete -> count: qdrant_points 0, connector_instances 0, sync_logs 0
- [ ] 12 cleanup              -> {"removed": true}
```

### Step notes

**2. Login.** Open `http://127.0.0.1:3100/dashboard/connectors` with `new_page`. Sign in as `jordan.lee@apexmanaged.co.nz` (password in `data/apex-msp-scenario/manifest.json`). `support@shopmax.com` from `AGENTS.md` does not exist in the dev DB. Select the workspace with `fill` on the "Select workspace" combobox, passing the seeded `workspace` name.

**3 and 4. Connected tab and settings.** Tab buttons start with their label, so find them with `[...document.querySelectorAll('button')].find(b => b.innerText.startsWith('Connected'))`. Press `Escape` to close the wizard without saving.

**5. Sync.** Run `fx activate INSTANCE_ID`, reload the page, open Connected and click Sync. A 409 from the API means beat started the attempt first, which is fine.

**6. Wait.** `evaluate_script` times out on long calls. Poll in calls of 25 seconds or less and repeat:

```js
async () => {
  for (let i = 0; i < 25; i++) {
    const t = document.body.innerText;
    if (!/syncing/i.test(t) && /Last sync:/.test(t) && !/Last sync: Never/.test(t))
      return t.match(/Last sync:[^\n]*/)[0];
    await new Promise((r) => setTimeout(r, 1000));
  }
  return "still syncing";
};
```

**7. Sync history.** Open it with `button[title="View sync logs"]`. Compare N against the scripted check's expectations for the same repo.

**9. Chat.** Go to `/dashboard`. `type_text` does not focus the composer: use `take_snapshot`, `fill` the message textbox, then `click` the send button. Ask a question only the repo can answer. For the default repo: "What does the Kids Chess Teacher app teach, and how does it help kids learn board coordinates?" Then `wait_for` `["Sources"]` with `timeout: 180000`. Check that the answer quotes repo facts (A1 to H8 coordinates, voice) and that each source links to the repo on GitHub.

**10. Disconnect.** `confirm()` blocks the page, so click inside a timer and return first, then read and accept the dialog:

```js
() => {
  const d = document.querySelector('button[title="Disconnect"]');
  if (!d) return "no disconnect button";
  if (d.disabled) return "disabled";
  setTimeout(() => d.click(), 50);
  return "clicking";
};
```

Then call `handle_dialog` with `action: "accept"`. Compare the dialog text with `DISCONNECT_CONFIRM_MESSAGE` in `frontend/src/components/connectors/instance-row.tsx`.

**12. Cleanup.** Always run cleanup, including after a failure. If the page then shows 403s or "Failed to fetch documents", it still holds the deleted workspace: reload and pick another workspace.

## Reading results

- Check backend state yourself with `fx count`. Do not trust UI text alone.
- A `Last sync` hours off means datetimes lost their UTC offset. API datetimes must end in `+00:00` (`UtcDatetime` in `app/models/schemas.py`).
- Compare findings with the known open issues in `docs/CONNECTOR_EXTENSION.md`, section "Browser check on :3100". Report only new findings as new.
- Read the browser console with `list_console_messages` and failed calls with `list_network_requests`. A 4xx or 5xx from :8100 during a step fails that step.

## Incident memory

Connector delete is not the incident-memory check. When the slice is approval, citations, or the context graph, run `docs/eval/CONSULTANCY_DEMO.md` on the Alder Civic / Rates Notice Portal workspace. `--check` asserts the indexed knowledge and GitHub sources. `--check --expect-approval` asserts the saved NL-3104 resolution and its `RESOLVED_BY` link. Do not reuse the github-e2e fixture for that story.

## Report

```markdown
Browser check on :3100, <date>, repo <repo>, tenant <id>/project <id>

| Step | Result | Evidence |
| --- | --- | --- |
| 5 sync | pass | progress, Stop, Disconnect disabled (02-syncing.png) |
| 11 backend after delete | pass | qdrant_points 0, instances 0, sync_logs 0 |

Not verified: auth and tenant isolation (AUTH_DISABLED on dev), OAuth creation.
New findings: ...
Cleanup: removed true.
```

Embed the key screenshots in the reply. Record new findings in `docs/CONNECTOR_EXTENSION.md` and the stopping point in `HANDOFF.md`.
