# ShopMax Org Scenario — E2E Gap Analysis

**Date:** 2026-08-13  
**Scenario:** `data/shopmax-org-scenario/` (INC-8841 / PG-001 flash-sale payment timeouts)  
**Runner:** `backend/scripts/e2e_org_scenario.py`  
**Last report:** `docs/eval/org-scenario-last-run.json`

## End goal (held constant)

Typical org knowledge (docs, tickets, git, pipelines, chat, email) → unified tenant/project memory → natural-language questions → agentic triage/RCA/fix guidance → (eventual) assisted issue sorting/resolution without replacing Jira/ADO.

## What we ran

1. **Ingest (full):** scenario markdown + ecommerce KB (specs, known issues, **KT sessions**) + email + source zip → **20/20 HTTP 200** into tenant `ShopMax Org Scenario` / project `Checkout Platform` (tenant_id=12, project_id=15 on this machine).
2. **Deep agent modes (local Ollama `llama3.2:1b`):** `root_cause` and `fix_plan` **passed** with grounded keywords + citations; `triage` asked clarifying questions then timed out; `incident_commander` **timed out** (~5–10+ min with verify/grade loops).
3. **Fast pass (`--fast` → `pipeline` mode):** **6/6 queries passed** keyword/citation checks (~54s on 2026-08-13 re-seed).
4. **Value-prop live ask (MCP):** Flash Friday timeout query returned **PG-001** + pool exhaustion linkage with citations to `payment-known-issues.md`, `SHOP-8841`, escalation email, runbook. Demo guide: [`VALUE_PROP_DEMO.md`](VALUE_PROP_DEMO.md).

## Capability vs end goal

| Slice | Status | Evidence |
|-------|--------|----------|
| Bring docs + tickets + code + chat + email into one KB | **Capable (via ingest APIs)** | All scenario files ingested; citations mixed runbook / SHOP-8841 / PG-001 / email |
| Live connector-typed citations (`jira_issue`, `slack_message`, …) | **Partial** | Fixtures landed as `document`/`email`/`source_code` unless live syncers run |
| NL Q&A with citations | **Capable** | 6/6 fast-pass; prior deep-pass RCA/fix plan retrieved pool exhaustion + v3.2.1 |
| Agentic triage / RCA / fix plan / IC modes | **Capable as advisors; fragile locally** | Modes exist; deep modes slow/timeout on small local LLM; triage clarifies unless fields present / `suppress_clarification` |
| CI/CD / pipeline ingestion | **Missing** | No pipeline/Actions connector in catalog |
| Auto-sort issues (label/priority/assignee) | **Missing** | No write APIs |
| Auto-resolve / unattended ticket mutation | **Missing (by design P0)** | Automation → `AutomationRun` only; human approve → optional Jira **comment** |
| AUTH_DISABLED tenant UX | **Gap** | `/api/auth/me` lists first DB user's tenants; `/api/tenants` lists all — E2E must use `/api/tenants` |
| Rerank dependency | **Gap** | `flashrank` missing → `rerank_failed_degrading` |

## Gaps ranked for product

1. **P0 product:** Pipeline/CI connector (build logs, failed gates) — scenario depends on `checkout-deploy #4412` evidence.
2. **P0 product:** Ticket event → advisory agent works; **auto sort/resolve still absent** (labels/transitions/GitHub write-back). Keep human gate; add structured “suggested actions” UI if not present.
3. **P1 DX:** Chat API cannot pass `suppress_clarification` (automations can) → interactive triage blocks headless eval/bots.
4. **P1 quality:** Small local models leak prompt/JSON; deep modes amplify latency via grade/verify retries.
5. **P2:** Fixture E2E cannot prove live Jira/Slack citation types without sandbox connectors.
6. **P2:** `AUTH_DISABLED` `/me` vs `/tenants` inconsistency.

## Minimum local GitHub automation smoke (2026-08-13)

**Goal:** prove issue-event → webhook → Celery automation → triage without ngrok/live OAuth.

**Setup done**
- Postgres/Qdrant/Redis already up
- Local Celery worker: `celery -A app.celery_app worker` (Docker celery image pull failed 403)
- Seeded GitHub connector instance `Local GH lab` for repo `shopmax/checkout-platform-lab`
- Automation: `Local GH issue triage (min setup)` on `issues` + filter `action=opened`, mode `triage`

**Test**
```bash
cd backend && source .venv/bin/activate
celery -A app.celery_app worker -l info -Q celery,connector_index --concurrency=2
python scripts/min_github_automation_smoke.py
```

**Result:** PASS — signed `POST /api/webhooks/github` accepted, automation dispatched, `AutomationRun` completed with citations against ShopMax scenario KB.

**Still not in this min path**
- Live GitHub OAuth connect / real Actions → Issue (needs `gh auth login` + ngrok/cloudflared)
- Docker `celery-worker`/`celery-beat` images (registry 403)
- Frontend
- Real Jira webhook secret / tunnel

## How to re-run

```bash
docker compose up -d postgres qdrant redis
cd backend && source .venv/bin/activate
OLLAMA_CHAT_MODEL=llama3.2:1b RAG_KG_ENABLED=false uvicorn app.main:app --port 8000
# full ingest + deep modes (slow on local LLM):
python scripts/e2e_org_scenario.py --out ../docs/eval/org-scenario-last-run.json
# seeded tenant fast NL check:
python scripts/e2e_org_scenario.py --skip-ingest --fast --tenant-id 12 --project-id 15 \
  --out ../docs/eval/org-scenario-last-run.json
```

## Constraints for future agents

- Keep systems of record (Jira/ADO/GitHub) — Contexto advises and remembers; do not auto-close tickets without explicit product + audit design.
- Scenario storyline is ShopMax checkout / PG-001 / SHOP-8841 — extend fixtures rather than inventing a second demo org unless needed.
- Prefer updating `expected_queries.json` when changing acceptance keywords.
