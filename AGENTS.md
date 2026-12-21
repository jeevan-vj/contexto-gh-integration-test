# Contexto: agent guide

Contexto is tenant/project-scoped incident memory. It ingests from systems of record, retrieves similar past evidence, synthesizes cited guidance, and exposes it through the UI, `/v1/chat/completions`, the CLI and MCP. Retrieval quality, ingestion identity, tenant/project isolation and citations are the product. The LLM is a reasoning engine over that memory.

Start each session with `HANDOFF.md`. Rituals live in `.cursor/commands/`: `next-slice`, `spec-tdd`, `verify-slice`, `session-handoff`, `commit-slice`, `adr-new`, `stab-pick`. Full workflow: [`docs/AI_DEVELOPMENT_WORKFLOW.md`](docs/AI_DEVELOPMENT_WORKFLOW.md).

## Scope guardrails

Reject or escalate work that:

- replaces Jira/ADO, Confluence/SharePoint, GitHub/Azure Repos, Slack/Teams or Cursor instead of integrating with them;
- adds agents, chat UI or workflow without improving recall, citations, isolation or source-of-record integration;
- would still "work" with citations or tenant filters removed;
- chases Onyx/Jan feature parity.

Boundary decisions: [ADR-0001](docs/architecture/ADR-0001-contexto-system-boundary.md), [ADR-0002](docs/architecture/ADR-0002-reference-app-deviations.md). Problem and end goal: [`docs/PROBLEM_STATEMENT.md`](docs/PROBLEM_STATEMENT.md).

## Graph contract

Defined in `backend/app/agents/graph.py`:

```
gatekeeper → clarify → END
           → [triage] → planner → retrieve → agent_tools → rerank → grade
grade → retrieve (retry) | web_search → synthesis | synthesis
synthesis → verify → retrieve (retry) | mode_router → mode node → END
any node → end_on_error
```

Retries are bounded. `agent_tools` and `web_search` run inside the retrieve path, after tenant-scoped retrieval. Modes change the post-synthesis contract only ([`docs/AGENT_MODES.md`](docs/AGENT_MODES.md)).

- Do not add nodes, tool loops or retrieval paths that bypass `Retrieve` or tenant/project filters without an ADR.
- Synthesis stays evidence-bound and citation-first. Outputs separate what the team approved from what it applied and verified, and state what the evidence leaves unknown.
- The chat route (`_invoke_graph_to_queue` in `backend/app/api/chat.py`) owns `STREAM_END`. Ruff blocks the import elsewhere. SSE contract: [`docs/API.md`](docs/API.md#chat).
- A chat run outlives its HTTP response ([ADR-0006](docs/architecture/ADR-0006-chat-run-decoupled-from-response.md)). Frames go through `app/chat_runs/` so reattach can replay them. Every turn ends `completed`, `interrupted` or `failed`, and only `completed` answers feed history and memory.

## Environments

| | Frontend | API | Data |
| --- | --- | --- | --- |
| Daily production (launchd) | :3000 | :8000 | `contexto_*_data` volumes, `~/.contexto/prod` |
| Git checkout (development) | :3100 | :8100 | `contexto_dev_*` volumes |

- Develop and debug against :8100. Never point tests, scripts or migrations at :8000 or production volumes unless the task is a deploy.
- Promote with `./scripts/deploy-prod.sh` only from a tree without unrelated WIP. `rollback-prod.sh` does not reverse Alembic. See [`docs/LOCAL_PRODUCTION_DEPLOYMENT.md`](docs/LOCAL_PRODUCTION_DEPLOYMENT.md).
- Config reference: `.env.example`. Routes: [`docs/API.md`](docs/API.md) and `http://127.0.0.1:8100/docs`.

```bash
./start-dev.sh                                               # full isolated stack
bash backend/scripts/start_backend_local.sh --with-infra --install
bash backend/scripts/start_backend_local.sh --auth-disabled  # local only
```

## Verify

```bash
cd backend && pytest -q && ruff check app tests && lint-imports
HYPOTHESIS_PROFILE=ci pytest tests/properties -q      # deep: HYPOTHESIS_PROFILE=deep before risky merges
cd frontend && npm run test
```

Scenario evals against :8100: `backend/scripts/e2e_org_scenario.py` (ShopMax, [`docs/eval/ORG_SCENARIO_GAPS.md`](docs/eval/ORG_SCENARIO_GAPS.md)) and `backend/scripts/e2e_enterprise_msp.py` (tenant isolation, [`docs/eval/ENTERPRISE_MSP_DEMO.md`](docs/eval/ENTERPRISE_MSP_DEMO.md)). Incident memory and the context graph: [`docs/eval/CONSULTANCY_DEMO.md`](docs/eval/CONSULTANCY_DEMO.md) (`seed_consultancy_demo.py --check`, then `--expect-approval` after a human approval).

Already enforced by tooling, so not restated here: Qdrant access only via `app.vectordb`, naive UTC via `app.timeutil.utc_now_naive()`, no inline imports, layer boundaries, `STREAM_END` ownership, and citation `source_type` parity across the backend literal, synthesis labels and the frontend union. When a check blocks you, fix the code. Do not add `per-file-ignores` or `noqa`; `test_static_contracts.py` fails if the Qdrant baseline grows.

## Invariants that need judgement

### Tenancy and auth

- Every DB query, Qdrant filter, Neo4j projection, document read and MCP call is tenant-scoped. Project-scoped API keys stay bound to their project.
- Non-JWT entry points (GitHub webhook HMAC, OAuth `state`, `ctxo_` keys, `/health*`) each verify their own credential and fail closed. Do not add unauthenticated routes.
- Background tasks re-check tenant and resource ownership instead of trusting queued payloads.
- Generic chat (`scope_mode: "all_authorized"`) is JWT-only, rejects attachments, and stays off `/v1/chat/completions`.

### Ingestion and connectors

Design and recipe: [`docs/CONNECTOR_EXTENSION.md`](docs/CONNECTOR_EXTENSION.md).

- `source_name` is ID-based and stable, never derived from a title or display name, or dedup and delete reconciliation drift.
- Delete unseen items only after a complete listing of that project or space (EKR-004).
- Full syncs run as framework attempts (`app/connectors/framework/`, ADR-0005). Checkpoints resume failed attempts, cursors apply only when an attempt completes, and native connectors (Jira) prune from slim listings. Other syncers run through `LegacySyncerConnector`. With Celery on, batches index on the `connector_index` queue. Beat `check_for_connector_runs` (every 60s) decides per instance with `scheduler.should_sync`. `POST /api/connectors/instances/{id}/sync/cancel` stops an attempt at its next batch. Spec: [`docs/CONNECTOR_FRAMEWORK_SPEC.md`](docs/CONNECTOR_FRAMEWORK_SPEC.md).
- Sync threads open their own `SessionLocal()` and close it in `finally`. Write progress only through `BaseSyncer._report_progress()`, which throttles DB writes.
- Connector credentials use the Fernet path in `backend/app/connectors/crypto.py`. Never log tokens.
- MCP `ingest_text` accepts Markdown or plain text only: no client paths, URL fetch or binaries, and a curator/admin key is required ([`docs/AIR_GAPPED_DEPLOYMENT.md`](docs/AIR_GAPPED_DEPLOYMENT.md)).

### Incident memory

- Drafts never write Qdrant. Approve persists one `IncidentResolution` per session (idempotent) and rejects evidence IDs the session never retrieved.
- Marking a session resolved indexes nothing.
- Automatic Qdrant writes are allowed only as task-scoped `conversation_memory` (ADR-0007): one chunk per session on a `completed` turn, recalled strictly by `task_id`, ranked below `resolved_incident`. All other memory writes stay human-gated.

### Schema

- A schema change needs an Alembic revision in `backend/alembic/versions/` and an entry in [`docs/migrations.md`](docs/migrations.md).
- Add an `_ensure_*` backfill in `init_db()` only when local databases that skip Alembic need the column. `create_all()` never adds columns to existing tables.
- The Neo4j context graph is a rebuildable projection with no Alembic revision. Postgres stays canonical and Qdrant stays the evidence index.

## Verification gate for every change

Use `contexto-verify` and [the verification strategy](docs/verification/STRATEGY.md).
Run `python3 scripts/verification/verify.py plan` before editing and on the final diff.
For branches pass `--base` with the merge base. Add behavior impacts the paths miss.
Map changes to [acceptance criteria](docs/verification/ACCEPTANCE_MATRIX.md), test first,
run `/verify-slice` and the required suites, and retain final-diff evidence. Use the guarded
browser suite on :3100/:8100, never the default production ports. A fresh factory-validator
reruns required checks before handoff. Missing, stale, skipped or failed required evidence
blocks completion. Stop after two failed fix loops. CI alone does not approve a release.

## Local model quirks

- Small Ollama models return the non-streaming JSON object or echo `Evidence:` arrays. Fix new leak shapes in `backend/app/agents/synthesis.py` and `frontend/src/lib/assistant-answer.ts`, with a test in `backend/tests/test_synthesis_streaming.py`.
- The Postgres LLM knowledge graph (`RAG_KG_ENABLED`) was removed in Phase 0. The Neo4j context graph (`RAG_CONTEXT_GRAPH_ENABLED`) is separate and stays off for dev loops.

Symptoms and fixes: [`docs/engineering/issues.md`](docs/engineering/issues.md#troubleshooting-quick-reference).

## Docs that ship with code

| Change | Update |
| --- | --- |
| Architecture, tenancy, auth, integrations | ADR in `docs/architecture/` |
| Schema | `docs/migrations.md` |
| Routes, SSE events, request/response contracts | `docs/API.md` and the domain doc |
| Setup, env vars, ports | `AGENTS.md` Environments, `.env.example` |
| Hard bug or platform quirk | `docs/engineering/issues.md` |
| Stopping point | `HANDOFF.md` |

Other references: [`docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`](docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md), [`docs/RAG_TUNING.md`](docs/RAG_TUNING.md), [`docs/EMBEDDING_OPS.md`](docs/EMBEDDING_OPS.md), [`docs/SOURCE_CONFLICTS.md`](docs/SOURCE_CONFLICTS.md), [`docs/CHAT_STREAMING_HARDENING_BACKLOG.md`](docs/CHAT_STREAMING_HARDENING_BACKLOG.md), [`docs/CLI.md`](docs/CLI.md). Test login: `support@shopmax.com` / `shopmax2024`.
