# Project Status

Current branch: `main` (local dirty tree)

Current milestone: CG-1 Neo4j incident context graph

Completion percentage: incident vertical slice implemented and unit/backend verified; live Neo4j image pull blocked by Zscaler

---

## Completed (this slice)

- **CG-1 (2026-08-16):** Rebuildable Neo4j Community projection for `jira_issue` + approved `resolved_incident`.
  - ADR: [`docs/architecture/ADR-0004-context-graph-projection.md`](docs/architecture/ADR-0004-context-graph-projection.md)
  - Spec: [`docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`](docs/INCIDENT_CONTEXT_GRAPH_SPEC.md)
  - Store/projection/search: [`backend/app/context_graph/`](backend/app/context_graph/)
  - Flag: `RAG_CONTEXT_GRAPH_ENABLED` (default off). Postgres LLM KG (`RAG_KG_ENABLED`) is unchanged.
  - Staging profile enables the context graph; production profile keeps it off.
  - Approval is idempotent per automation run and retains evidence IDs / citations / verification.
  - Retrieval expands vector seeds through allow-listed temporal paths, then RRF-merges; citations stay Qdrant chunk IDs.
  - Local prod: pinned Neo4j, `127.0.0.1:7687`, external volume `contexto_neo4j_data`, restore rebuild via `backend/scripts/rebuild_context_graph.py`.
  - Restored missing KG fixture: [`data/sample_docs/kg_test_doc.md`](data/sample_docs/kg_test_doc.md).

---

## Verification (2026-08-16)

**Passed**

- `pytest tests/test_context_graph_*.py tests/test_incident_memory.py tests/test_production_deployment_contract.py tests/test_rag_profile.py tests/test_local_health.py tests/test_kg_enqueue.py` → green
- Full backend suite: `pytest tests/ -q --ignore=tests/test_e2e_kg.py -m "not neo4j and not integration"` → **746 passed**, 1 deselected
- In-process E2E: `python backend/scripts/e2e_test_context_graph.py` → `status=ok`, tenant isolation held
- Browser business case (system Chrome, 2026-08-16): `npx playwright test e2e/shopmax-incident.spec.ts` → **1 passed (1.1m)**
  - Login `org-scenario@shopmax.com` → workspace **ShopMax Org Scenario** / project **Checkout Platform**
  - Flash Friday gateway-timeout query recalled **SHOP-8841**, prior **SHOP-2201** pool-exhaustion fix, and **PR-905**
  - Follow-up named pool size / retry; local `llama3` leaked `___CITATIONS_JSON___` in the second answer (known synthesis wrapper issue)
  - Screenshots: `tmp/cg1-browser/01-dashboard.png` … `05-root-cause-followup.png`
- IDE lints on touched Python context-graph / retrieval / incident-memory files → no errors

**Not run / blocked**

- Live Neo4j integration (`tests/test_neo4j_integration.py`): skipped locally; `docker pull neo4j:5.26.0-community` denied by Zscaler (same blob/CDN policy as LOCAL-PROD-1)
- Dedicated CI Neo4j job will run schema/MERGE/isolation when registry access is available
- Live chat/API incident retrieval against the durable Mac instance
- Golden eval vector-only vs vector+graph numbers (cases added; harness not re-run)

---

## Important decisions

- PostgreSQL remains canonical; Qdrant remains the evidence index; Neo4j is a rebuildable projection.
- Do not migrate `kg_*` or treat LLM-extracted facts as canonical.
- Parameterized static Cypher only; relationship types are allow-listed.
- Graph unavailability is fail-soft: vector retrieval stays up; enabled-but-down is a local-health failure.
- Restore must rebuild the graph so it cannot retain facts newer than restored canonical stores.

---

## Outstanding tasks

1. Retag/cache `neo4j:5.26.0-community` as `contexto-local/neo4j:5.26` once registry blobs are allowed, then start it from `docker-compose.infra-prod.yml`.
2. Run `pytest tests/test_neo4j_integration.py -m neo4j` against live Bolt.
3. Enable `RAG_CONTEXT_GRAPH_ENABLED` in staging and record vector-only vs vector+graph golden-eval deltas.
4. Rotate the live provider key still present in the ignored development `.env` if it has not already been revoked.

---

## Important files

- `backend/app/context_graph/`
- `backend/app/background/tasks/context_graph.py`
- `backend/scripts/rebuild_context_graph.py`
- `backend/scripts/e2e_test_context_graph.py`
- `docker-compose.yml`, `docker-compose.dev.yml`, `docker-compose.prod.yml`, `docker-compose.infra-prod.yml`
- `docs/architecture/ADR-0004-context-graph-projection.md`
- `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`

---

## Database changes

- No Alembic revision. Neo4j constraints are created by `initialize_schema()`.
- `IncidentResolution` approval is now idempotent on `automation_run_id` (application-level).
- Production Postgres remains at `0004_briefing_tables`.
