# Run the Northline consultancy verification

Use this check when a change touches incident memory, approval, citations, or the context graph. It proves a consultancy engagement, not a chat transcript: knowledge and GitHub land in one client project, a human approves a resolution, and a later incident is retrieved against that approval and the earlier change.

Dev stack only (`:3100` / `:8100`, Postgres `5433`, Qdrant `6334`, Neo4j `7688`). Daily production on `:3000` / `:8000` is out of this check. `AUTH_DISABLED=true` on the dev API, so the login can see every dev tenant. Isolation is not what this check proves.

Northline Digital is the consultancy. Alder Civic is the client tenant. Rates Notice Portal is the engagement.

## What a pass looks like

March 2026, incident **NL-2208**. Householders got two rates notices. The provider retried the same webhook after 90 seconds, and `WEBHOOK_REPLAY_WINDOW_SEC` was 30. Change **CHG-441** set the window to 300 and shipped portal **v2.4.1**. Known issue **KI-017** stays open. The table in `rates-known-issues.md` says a 360 second retry requires window **420** and a new change. Do not reuse CHG-441. Do not resend notices by hand.

December 2026, incident **NL-3104** is an open GitHub issue with the same symptom and a 360 second retry. That issue is not an approved resolution until you save one.

## Safety

- Run every backend command through `scripts/dev-env.sh`. `backend/.env` points at the production ports. The script exits unless the database, Qdrant, Neo4j, and API are the dev ports.
- Pass the GitHub token only as `GITHUB_E2E_TOKEN="$(gh auth token)"`. Do not print it, screenshot it, or write it to a file.
- Do not touch production workers (broker port `6379`).

## Load

Private repo [jeevan-vj/northline-rates-portal](https://github.com/jeevan-vj/northline-rates-portal): issue 1 is closed NL-2208, pull request 2 is merged CHG-441, issue 3 is open NL-3104. From the repository root:

```bash
GITHUB_E2E_TOKEN="$(gh auth token)" \
  bash .cursor/skills/contexto-browser-verification/scripts/dev-env.sh \
  python scripts/seed_consultancy_demo.py --repo jeevan-vj/northline-rates-portal
```

Ids land in `data/northline-consultancy/dev-seed.json`. Then assert the index. This command does not write:

```bash
bash .cursor/skills/contexto-browser-verification/scripts/dev-env.sh \
  python scripts/seed_consultancy_demo.py --check
```

`ok: true` here means the five knowledge files, one email, GitHub issues 1 and 3, pull request 2, and `webhook_replay.py` are in Qdrant for Alder Civic / Rates Notice Portal. `approval.status` is `pending` until you approve. The email point may use a temp upload name. That still counts.

## Login

| Field | Value |
| --- | --- |
| URL | http://127.0.0.1:3100 |
| Email | `jordan.lee@apexmanaged.co.nz` |
| Password | `apex-msp-2026` |
| Workspace | Alder Civic |
| Project | Rates Notice Portal |
| Model | `llama3.2:1b` |
| Mode | Pipeline |

`support@shopmax.com` from `AGENTS.md` is not in the dev database. Leave the mode control on its default. The option value is `pipeline`. Setting the visible label `Pipeline` sends an empty mode and the API returns 422.

`qwen3.5` and `llama3` have stayed on "Generating answer" on this machine. `gpt-4o-mini` returns HTTP 429 `credit_balance_exhausted` during synthesis, and the route drops the answer. Use `llama3.2:1b` unless you have confirmed another model answers.

The composer is a React textarea. Set the value through the native setter and an `input` event. Filling the DOM node alone leaves Send disabled.

## Checklist

Copy this and record the actual value beside each step.

```
- [ ] 1  seed                 -> JSON with tenant_id, project_id, instance_id; sync_status completed
- [ ] 2  --check              -> ok true, memory.pass true, approval.status pending
- [ ] 3  documents            -> six completed jobs, including nl-2208-chg-441.eml
- [ ] 4  connector            -> Northline rates-notice-portal, active, last sync recent
- [ ] 5  first answer         -> NL-2208, CHG-441, window 300, KI-017 requires 420; sources include rates-known-issues.md and a GitHub issue or pull request
- [ ] 6  approve              -> issue key NL-3104, window 420, new change, no hand resend, later delay uses delay plus 60; session shows Resolved and In Memory
- [ ] 7  --check --expect-approval -> ok true, approval.status pass, graph_resolved_by true
- [ ] 8  new chat             -> cites the approved resolution and relates it to NL-2208 / CHG-441
```

### Questions

Ask this first, on a new session in the Rates Notice Portal project:

```
Alder Civic contact centre says householders got two rates notices for the same assessment today. The provider log shows the same webhook event id delivered again about 360 seconds later. The portal is still v2.4.1. What similar past incident do we have, what was approved then, and what window does the known-issues table require now?
```

Then use **Resolve & Save to Memory**. Set the issue key to `NL-3104`. Approve only after the draft states window 420, a new change, and no hand resend. Add the rule that a later provider delay uses that delay plus 60 seconds. Approval writes incident memory and projects the context graph. Sending the chat does not.

Ask this in a new chat:

```
Provider retries on the rates notice webhook are now 480 seconds apart and duplicate notices are back. What did we approve for NL-3104, and how does that relate to NL-2208?
```

Expect the approved NL-3104 record in the sources, and the March NL-2208 / CHG-441 precedent in the answer or the sources. The context graph badge counts linked records. It is not itself a citation. Step 7 is the pass for the link. A missing badge does not fail the check when `graph_resolved_by` is true.

```bash
bash .cursor/skills/contexto-browser-verification/scripts/dev-env.sh \
  python scripts/seed_consultancy_demo.py --check --expect-approval
```

`approval.status` is `fail` when the resolution is indexed and the graph link is missing, or the reverse. `pending` with `--expect-approval` is a fail.

## Known result (2026-12-15)

Do not file these again unless a new run differs.

Tenant 13, project 14, GitHub instance 10. `--check --expect-approval` returned `ok: true` with `graph_resolved_by: true` after the browser approval. The first answer cited the runbook, the known-issues article, closed GitHub issue 1, the README, and pull request 2, and stated window 420. The follow-up cited `resolved_incident_2` and related NL-3104 to CHG-441 and KI-017. The written answer did not restate window 420. The context graph badge did not appear. Neo4j still had NL-3104 `RESOLVED_BY` the approval.

Also observed, and left as-is:

- Pull request 2 is stored `merged: false` (`backend/app/connectors/syncers/github.py` reads `merged` from the list payload and defaults to false). The citation text says `Merged: False`. State is `closed`.
- Issue and pull-request chunks have no `file_path`. The file citation is separate: `src/webhook_replay.py` lines 1-20, `WEBHOOK_REPLAY_WINDOW_SEC = 300`, URL `.../blob/HEAD/src/webhook_replay.py`. Issue 3 does not name that file or the window 420. That window stays in the known-issues article and the approved NL-3104 record. Writing it back to GitHub is out of scope.
- The email point's Qdrant `source_name` is the temp upload filename.

Screenshots: `/tmp/contexto-ui-e2e/northline-01-documents.png` through `northline-05-followup.png`.

## Report

```markdown
Northline consultancy check, <date>, tenant <id>/project <id>

| Step | Result | Evidence |
| --- | --- | --- |
| 2 --check | pass | ok true, approval pending |
| 7 --expect-approval | pass | graph_resolved_by true |
| 8 new chat | pass | cited resolved_incident and NL-2208 |

Not verified: auth and tenant isolation (AUTH_DISABLED on dev).
New findings: ...
```

Record a new finding in this file under the dated result, and the stopping point in `HANDOFF.md`.
