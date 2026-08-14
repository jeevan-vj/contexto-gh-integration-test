# Microsoft 365 incremental sync specification

Date: 2026-08-06

## User stories

- As a curator, I connect SharePoint libraries and modern pages to a Contexto project with per-instance Graph app credentials.
- As a curator, I select Teams standard channels to index canonical threads for incident memory.
- As a curator, I select OneNote notebook sections to index page content.
- As an engineer, I expect only changed items to re-embed and deleted items to disappear from retrieval.

## Acceptance criteria

- Connector create/update/delete/sync requires curator or admin; read-only status/logs remain member-accessible.
- Only one active sync per connector instance; duplicate manual sync returns HTTP 409 with running sync metadata.
- SharePoint drive delta cursor advances only after successful drive sync; hash/eTag skip avoids embedding unchanged files.
- SharePoint modern pages index as `sharepoint_page` with stable ID `{site_id}/pages/{page_id}`.
- Teams threads index as `teams_thread` with stable ID `{team_id}/{channel_id}/{root_message_id}`.
- OneNote pages index as `onenote_page` with stable ID `{owner}/{notebook_id}/{section_id}/{page_id}`.
- Vector writes use stable point IDs and revision cleanup; payloads include `source_updated_at`.
- Graph auth supports per-instance app credentials and delegated OAuth tokens (Teams/OneNote).
- All Graph calls in CI are mocked; no live tenant credentials in tests.

## Out of scope (v1)

- Microsoft item-level ACL enforcement at query time
- Private Teams chats and tenant-wide message subscriptions
- Replacing SharePoint/Teams/OneNote as systems of record
- **Talking to Contexto from Teams** (Bot Framework / `@mention` / DM agent) — that is a future *callable trigger* surface, not M365 sync. See roadmap **TRIG-1..3** in [`RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`](./RAG_AND_JAN_IMPROVEMENT_ROADMAP.md) §15. This spec covers **ingest** of channel threads only (`teams_thread`).

## Roadmap IDs

- M365-0 foundation (ADR, RBAC, sync lock, Alembic)
- M365-1 vector correctness + CocoIndex pilot gate
- M365-2 Graph foundation
- M365-3 SharePoint completion
- M365-4 Teams
- M365-5 OneNote
- M365-UI Teams/OneNote setup pickers
- E8 index fingerprint
- E9 versioned vector replacement
- E10 connector-aware reindex hooks

---

## Operator configuration checklist (required before live use)

Product code for SharePoint sync, Teams/OneNote sync, and setup UI is shipped. **Live use still requires Entra + env + in-app setup.** Follow this checklist in order.

### A. Entra ID (Azure AD) app registration

Use one Microsoft app registration for Graph (SharePoint app credentials + Teams/OneNote delegated OAuth share the same client id/secret in Contexto).

1. Create an app registration in the target Microsoft tenant (or a multi-tenant app if you intentionally use `/common`).
2. Under **Authentication**, add a **Web** redirect URI matching Contexto:
   - Local default: `http://localhost:8000/api/connectors/oauth/callback`
   - Must equal `CONNECTOR_OAUTH_REDIRECT_URI` in `.env`.
3. Create a **client secret**; store it as `SHAREPOINT_CLIENT_SECRET`.
4. Add Microsoft Graph **delegated** permissions (Teams + OneNote OAuth):
   - Teams: `ChannelMessage.Read.All`, `Team.ReadBasic.All`, `Channel.ReadBasic.All`, `offline_access`
   - OneNote: `Notes.Read`, `offline_access`
5. Add Microsoft Graph **application** permissions needed for SharePoint crawl (sites/drives/files/pages as required by your tenant policy), then grant **admin consent** for the tenant.
6. Note the app **Application (client) ID** and **Directory (tenant) ID** for env vars below.

### B. Contexto environment variables

Set in backend `.env` (see root [`.env.example`](../.env.example)):

| Variable | Purpose |
|---|---|
| `SHAREPOINT_TENANT_ID` | Entra directory/tenant GUID (app-credential + token refresh paths) |
| `SHAREPOINT_CLIENT_ID` | Same app client ID for SharePoint **and** Teams/OneNote OAuth |
| `SHAREPOINT_CLIENT_SECRET` | App client secret (shared) |
| `CONNECTOR_ENCRYPTION_KEY` | Fernet key; required to store OAuth tokens at rest |
| `CONNECTOR_OAUTH_REDIRECT_URI` | Must match Entra redirect URI |
| `FRONTEND_BASE_URL` | Post-OAuth redirect target (e.g. `http://localhost:3000`) |

Optional feature flags (defaults are fine for first sandbox):

| Variable | Default | Notes |
|---|---|---|
| `M365_TEAMS_ENABLED` | `true` | Set `false` to disable Teams syncer |
| `M365_ONENOTE_ENABLED` | `true` | Set `false` to disable OneNote syncer |
| `M365_SHAREPOINT_PAGES_ENABLED` | `true` | Modern pages alongside documents |
| `M365_TEAMS_NOTIFICATIONS_ENABLED` | `false` | Keep off unless Graph change notifications are wired |

Generate encryption key if missing:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### C. In-product setup (curator or admin)

**Teams / OneNote (delegated OAuth)**

1. Open Dashboard → Connectors as a curator/admin.
2. Connect **Microsoft Teams** or **OneNote** → complete Microsoft login as a user who can see the target teams/notebooks.
3. After redirect, select scopes in the picker:
   - Teams: standard channels only (`team_id` + `channel_id` stored; private/shared channels are not listed).
   - OneNote: notebook sections (`owner` + `notebook_id` + `section_id`).
4. **Save & Start Sync**. Instance config must keep `auth_mode: delegated` (set automatically on OAuth create and when scopes are PATCHed).
5. Confirm Connected tab shows channel/section counts and sync status completes without auth errors.

**SharePoint (app credentials — different path)**

1. Connect **SharePoint** and provide site URLs (optional library name filter).
2. Uses app credentials from env / instance config (not the Teams/OneNote OAuth user token).
3. Save & sync; confirm documents/pages index.

### D. Smoke validation (sandbox)

Before production enablement:

1. Sync completes for at least one SharePoint site, one Teams channel, and one OneNote section.
2. Ask a chat question that should hit that content; citations show `sharepoint_*` / `teams_thread` / `onenote_page` as appropriate.
3. Record failures in [`docs/engineering/issues.md`](engineering/issues.md).

### E. CocoIndex shadow pilot (staging only)

- Install optional dep: `pip install -e ".[index]"` in `backend`.
- Env (see `.env.example`):
  - `COCOINDEX_PILOT_ENABLED=true` — dual-write canonical sources to `COCOINDEX_PILOT_COLLECTION`
  - `COCOINDEX_PILOT_COLLECTION=knowledge_chunks_cocoindex_pilot`
  - `COCOINDEX_PILOT_STRICT=false` — set `true` in staging failure-injection runs
- SharePoint **documents and pages**, Teams threads, and OneNote pages all route through `index_canonical_record` (documents extract text then canonical-index with `source_updated_at`).
- Run go/no-go harness and record results in [`docs/indexing/COCOINDEX_PILOT_GONOGO.md`](indexing/COCOINDEX_PILOT_GONOGO.md):
  - `python scripts/run_cocoindex_pilot_eval.py --mode contract` (CI)
  - `python scripts/run_cocoindex_pilot_eval.py --mode staging ...` (sandbox)
- Keep production `COCOINDEX_PILOT_ENABLED=false` until signed GO.

### F. Still optional / later

- Live Microsoft sandbox sign-off (required for prod confidence; not automated in CI).
- SharePoint discovery pickers (`/sites`, `/libraries`) — APIs exist; UI still uses textareas.
- **Teams ask bot (TRIG-1)** — Azure Bot / Teams app that calls Contexto RAG (`/v1/chat/completions`); not part of incremental sync. Product framing and acceptance criteria live in the roadmap §15.

### Auth invariants (do not break)

- Teams/OneNote discovery uses Graph `/me/...` → instance `config.auth_mode` must be `delegated`.
- Do not PATCH Teams scopes via Slack-style `channels: string[]`; use `teams_channels` list-of-dicts.
- Config stores Graph IDs; display names are UI labels only.
- Create/update/delete/sync require curator/admin; discovery read endpoints are member-readable.
