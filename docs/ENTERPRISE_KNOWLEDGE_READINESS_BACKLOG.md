# Make Contexto ready for enterprise knowledge use

Last updated: 2026-11-09  
Content type: Reference  
Status: Active backlog

This backlog turns the enterprise knowledge review into claimable, PR-sized slices. Each agent picks one ready item, writes tests before production code, implements only that item, and records independent validation evidence.

The goal is to make Contexto a trusted enterprise incident-memory and knowledge-retrieval layer. Contexto continues to integrate with systems of record. It does not become a wiki authoring tool, ticket tracker, team messenger, or general business graph.

## How agents use this backlog

1. Pick the highest-priority `todo` item whose dependencies are `done`.
2. Confirm that no other `in_progress` item lists the same primary target files.
3. Change `Status` to `in_progress`. Set `Claim` to the factory run ID.
4. Start a factory run:

```text
/factory-run Implement EKR-001 from docs/ENTERPRISE_KNOWLEDGE_READINESS_BACKLOG.md only. Claim the item before planning.
```

5. Follow spec-driven test-driven development. Add failing tests before production code.
6. Run every required verification command listed on the item.
7. Use a fresh validator session. A required command that cannot run is a failed validation, not a pass.
8. Update the item to `done` only after code, tests, docs, review, and validation pass.
9. Append one progress-log entry with the run ID, changed files, commands, results, and follow-up risks.

Use these status values:

- `todo`: Ready when dependencies are complete
- `in_progress`: Claimed by one factory run
- `blocked`: Waiting for a decision, dependency, or environment
- `done`: Implemented, independently validated, and documented
- `deferred`: Postponed with a recorded reason

Use these priorities:

- `P0`: Tenant isolation, unauthorized access, or indexed-data corruption
- `P1`: Provenance, retrieval trust, governance, or production reliability
- `P2`: Knowledge discovery, graph transparency, or operational improvement

## Completion gate for every item

An item is complete only when all applicable checks pass:

- Every acceptance criterion has a test or deterministic inspection.
- The focused test failed for the expected reason before implementation.
- The focused tests pass after implementation.
- Related backend or frontend regression tests pass.
- Cross-tenant and cross-project negative tests pass for scoped behavior.
- Lints and type checks pass for touched files.
- API, schema, security, and operational docs match the implementation.
- A fresh validator records `Verdict: PASS`.
- `HANDOFF.md` points to the next ready item at a stable stopping point.

Do not combine backlog items because they touch adjacent code. Create a follow-up item when implementation exposes new scope.

## Product and architecture invariants

Every implementation must preserve these rules:

- PostgreSQL remains canonical for users, tenants, sessions, approvals, and governance records.
- Qdrant remains the citation and retrievable-evidence authority.
- Neo4j remains a rebuildable incident projection.
- Every search, graph query, source read, and write enforces tenant scope.
- Project scope is validated against its tenant before data is read or written.
- Synthesis cannot cite evidence that retrieval did not return.
- Human approval remains required before a chat resolution becomes incident memory.
- External systems remain authoritative for authored pages, tickets, source code, and conversations.

## Dependency order

Work can proceed in these waves:

- **Wave 0, access and data integrity**: EKR-001 through EKR-005
- **Wave 1, provenance and durable memory**: EKR-006 through EKR-008
- **Wave 2, knowledge discovery**: EKR-009 through EKR-013
- **Wave 3, enterprise governance**: EKR-014 through EKR-017
- **Wave 4, production operations**: EKR-018 through EKR-020 and existing stability items

Items within a wave may run in parallel when their target files do not overlap.

## Task index

- [ ] EKR-001: Block self-enrollment into existing tenants
- [ ] EKR-002: Enforce tenant and project binding on every scoped write
- [ ] EKR-003: Bind chat attachments to owner and scope
- [ ] EKR-004: Separate connector delta sync from snapshot reconciliation
- [ ] EKR-005: Add repository-qualified source identity
- [ ] EKR-006: Persist citation chunk identity end to end
- [ ] EKR-007: Remove unsupported citation fallbacks
- [ ] EKR-008: Add a durable incident-memory projection outbox
- [ ] EKR-009: Add a tenant-safe evidence search API
- [ ] EKR-010: Build the search and evidence explorer UI
- [ ] EKR-011: Add incident-memory lifecycle APIs
- [ ] EKR-012: Build the incident-memory library UI
- [ ] EKR-013: Expose incident relationships and temporal context
- [ ] EKR-014: Define project-level authorization
- [ ] EKR-015: Enforce project-level authorization
- [ ] EKR-016: Add a durable governance audit ledger
- [ ] EKR-017: Add retention and deletion workflows
- [ ] EKR-018: Make deployment verification consume readiness
- [ ] EKR-019: Make Alembic the production schema owner
- [ ] EKR-020: Add off-host backup and restore validation

## Wave 0: Access and data integrity

### EKR-001: Block self-enrollment into existing tenants

- Priority: `P0`
- Status: `in_progress` (code, tests, and docs complete 2026-11-16; awaiting independent validation)
- Claim: `20261109-ekr-001`
- Dependencies: none
- Primary targets:
  - `backend/app/api/auth.py`
  - `backend/app/security/membership.py`
  - `backend/tests/test_api_auth.py`
- Problem: Registration joins a new user to an existing tenant when `tenant_name` matches. A person who knows the name can gain member access without an invitation.
- Implement:
  - Keep self-service creation for a new tenant.
  - Reject registration against an existing tenant.
  - Do not create a user or membership when the tenant already exists.
  - Keep invitation and enterprise provisioning out of this slice.
- Acceptance criteria:
  - New tenant registration creates one tenant, one user, and an admin membership.
  - Existing tenant registration returns a stable conflict response.
  - Existing tenant registration creates no user or membership.
  - Duplicate email and invalid payload behavior remain unchanged.
- Required verification:

```bash
cd backend
pytest tests/test_api_auth.py -q
pytest tests/test_api_auth.py -k "register" -q
```

- Docs:
  - Update `docs/OIDC_SSO.md` or the active authentication domain doc.
  - Record the enrollment decision in `docs/engineering/issues.md`.
- Out of scope: Invitations, Security Assertion Markup Language, System for Cross-domain Identity Management, and group provisioning

### EKR-002: Enforce tenant and project binding on every scoped write

- Priority: `P0`
- Status: `todo`
- Claim: unclaimed
- Dependencies: none
- Primary targets:
  - `backend/app/security/query_scope.py`
  - `backend/app/api/ingest.py`
  - `backend/app/api/sessions.py`
  - `backend/app/api/connectors.py`
  - `backend/app/api/chat.py`
  - `backend/tests/test_scope_integrity.py`
- Problem: Several write paths accept a project or session without proving that it matches the request tenant and project.
- Implement:
  - Extract one reusable tenant-project validation function.
  - Apply it to document, video, email, source-code, and text ingestion.
  - Apply it to session creation and connector creation.
  - Require a scoped chat request to match the selected session tenant and project.
  - Recheck resource scope inside background jobs.
  - Replace the six duplicate project validators (`query_scope`, `text_job`, `api_keys`, `briefings`, `local_health`, `tenants`) with the shared function.
  - Add the missing role check to `POST /api/ingest/source-code-git` and the role recheck to the connector OAuth callback.
  - Stop syncers from writing to `project_id=0` when a connector instance has no project.
  - Recheck ownership at the start of document ingest, reindex, connector sync, KG extraction, and context-graph projection tasks.
- Decision (2026-11-16): a project that belongs to another tenant returns `404`, so project IDs from other tenants are not disclosed.
- Acceptance criteria:
  - A project from another tenant returns `404` before storage, database, vector, or provider writes.
  - A user who belongs to two tenants cannot save tenant A evidence into a tenant B session.
  - Valid tenant-project requests keep their current behavior.
  - Background jobs reject queued resources whose current ownership does not match the queued scope.
- Required verification:

```bash
cd backend
pytest tests/test_scope_integrity.py -q
pytest tests/test_api_ingest.py tests/test_api_sessions.py tests/test_api_connectors.py -q
```

- Docs:
  - Update the tenant-isolation section in `AGENTS.md`.
  - Add the shared validation invariant to `docs/engineering/issues.md`.
- Out of scope: Project-level membership and access-control lists, covered by EKR-014 and EKR-015

### EKR-003: Bind chat attachments to owner and scope

- Priority: `P0`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-002
- Primary targets:
  - `backend/app/api/chat.py`
  - `backend/app/agents/attachments.py`
  - `backend/app/models/db.py`
  - `backend/alembic/versions`
  - `backend/tests/test_chat_attachments.py`
- Problem: Attachment processing resolves a client-provided URL to a tenant storage path without proving that the attachment belongs to the current user, session, and request scope.
- Implement:
  - Add a persisted attachment record with owner, tenant, project, storage key, content type, size, and lifecycle timestamps.
  - Accept an attachment ID in chat requests. Do not authorize from a client-provided storage URL.
  - Validate owner, tenant, project, and session before reading content.
  - Remove attachment files when their owning session is deleted.
  - Store files under a server-generated key. Add `resolve()` plus containment guards to the serve and process paths; `{filename:path}` accepts `..` today.
  - Today `agents/attachments.py` reads the tenant ID from the URL and never compares it to the request tenant. That cross-tenant read is the primary bug.
- Decision (2026-11-16): messages that stored only attachment URLs still render in history but are refused as new chat input. No backfill.
- Acceptance criteria:
  - The uploader can use an attachment in its matching scoped session.
  - Another user, tenant, project, or session receives `404` or `403`.
  - A guessed attachment ID or forged URL cannot read a file.
  - Session deletion removes database attachment records and local files.
  - Migration upgrade and downgrade behavior is documented and tested.
- Required verification:

```bash
cd backend
pytest tests/test_chat_attachments.py -q
pytest tests/test_api_chat.py tests/test_api_sessions.py -q
alembic upgrade head
```

- Docs:
  - Update `docs/migrations.md`.
  - Record attachment ownership and deletion behavior in `docs/engineering/issues.md`.
- Out of scope: Malware scanning and content classification

### EKR-004: Separate connector delta sync from snapshot reconciliation

- Priority: `P0`
- Status: `todo`
- Claim: unclaimed
- Dependencies: none
- Primary targets:
  - `backend/app/connectors/syncers/base.py`
  - `backend/app/connectors/syncers/jira.py`
  - `backend/app/connectors/syncers/confluence.py`
  - `backend/tests/test_connector_delta_reconciliation.py`
- Problem: Jira and Confluence use an updated-since cursor, then delete every ledger item not returned by that partial query.
- Implement:
  - Distinguish a complete snapshot from a delta result in the sync contract.
  - Reconcile unseen items only after a complete, successful snapshot.
  - Keep unchanged ledger items during delta runs.
  - Do not advance the cursor after a partial provider failure.
  - Process explicit provider tombstones when available.
  - Reconcile only the scopes that succeeded, by `source_name` prefix (`PROJECT/` for Jira, `SPACE/` for Confluence).
  - Touch the ledger row when `_ingest_if_changed` skips empty text, so the item is not treated as deleted.
  - Fail the Jira issue when its comment fetch fails instead of ingesting it without comments.
  - Apply the same contract to Azure DevOps and OneNote, which call `_reconcile_deletes`.
- Decisions (2026-11-16):
  - Keep one cursor per Jira project or Confluence space. Save it only when that scope succeeds.
  - Reconcile upstream deletions with a periodic complete snapshot, configurable per connector instance.
- Acceptance criteria:
  - A second delta run with one changed item keeps all unchanged indexed items.
  - A complete snapshot removes an upstream-deleted item.
  - A failed project or page fetch performs no reconciliation and does not advance the cursor.
  - Jira and Confluence follow the same base contract.
- Required verification:

```bash
cd backend
pytest tests/test_connector_delta_reconciliation.py tests/test_connector_delta.py -q
pytest tests/test_connectors_syncers.py tests/test_m365_syncers.py tests/test_sharepoint_syncer.py -q
```

Jira and Confluence syncer tests live in `test_connector_delta_reconciliation.py` (parametrized), not in separate files.

- Docs:
  - Update `docs/CONNECTOR_EXTENSION.md` with snapshot, delta, tombstone, and cursor semantics.
  - Record the data-loss failure mode in `docs/engineering/issues.md`.
- Out of scope: Provider webhook expansion

### EKR-005: Add repository-qualified source identity

- Priority: `P0`
- Status: `todo`
- Claim: unclaimed
- Dependencies: none
- Primary targets:
  - `backend/app/ingestion/source_code.py`
  - `backend/app/indexing/fingerprint.py`
  - `backend/app/indexing/versioned_upsert.py`
  - `backend/app/vectordb/delete.py`
  - `backend/tests/test_source_identity.py`
- Problem: Source-code point identity and stale-revision deletion use the relative path but omit the repository. Two repositories containing the same path can overwrite each other.
- Implement:
  - Add a stable `source_id` distinct from the display `source_name`.
  - Build source-code identity from provider, repository identity, and relative path.
  - Use `source_id` for point IDs, revisions, deletion, connector ledger identity, and graph projection identity.
  - Preserve readable citation names and repository metadata.
  - Provide a reindex or cleanup path for legacy source-code points.
  - Name the payload field `source_key` in code. `source_id` already names graph edge endpoints in `backend/app/context_graph`.
  - Fix synthesis to read the top-level payload `repo`. Source-code citations return `repo=None` today.
  - Make `_derive_repo_name` in `backend/app/api/ingest.py` owner-qualified. The last URL segment collides across organizations.
- Acceptance criteria:
  - Two repositories can index the same relative path without collision.
  - Updating one repository does not delete or replace the other repository’s points.
  - Re-ingesting one source keeps deterministic point IDs.
  - Citations retain repository and file-path fields.
  - The legacy cleanup or reindex path is idempotent.
- Required verification:

```bash
cd backend
pytest tests/test_source_identity.py -q
pytest tests/test_source_code_ingestion.py tests/test_indexing_versioned.py -q
```

- Docs:
  - Update `docs/CONNECTOR_EXTENSION.md`.
  - Update `docs/EMBEDDING_OPS.md` with the required reindex step.
- Out of scope: Renaming repositories while preserving identity, unless the provider exposes an immutable repository ID

## Wave 1: Provenance and durable memory

### EKR-006: Persist citation chunk identity end to end

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-005
- Primary targets:
  - `backend/app/agents/synthesis.py`
  - `backend/app/api/chat.py`
  - `backend/app/api/incident_memory.py`
  - `backend/app/models/schemas.py`
  - `frontend/src/types`
  - `backend/tests/test_session_resolution_memory.py`
- Problem: Display citations omit the retrieved chunk ID, and persisted chat traces do not retain the complete evidence ID set. Resolution drafts can lose graph-linkable provenance.
- Implement:
  - Include an immutable chunk ID in backend citation objects.
  - Persist the cited and retrieved evidence IDs in the assistant trace.
  - Keep the ID available to incident-memory drafting and approval.
  - Do not render internal IDs as primary UI labels.
- Acceptance criteria:
  - A persisted assistant message retains every cited chunk ID.
  - A resolution draft built from a real chat response contains the same cited evidence IDs.
  - Unknown model-supplied IDs remain rejected.
  - Generic and scoped chat preserve tenant metadata and evidence identity.
- Required verification:

```bash
cd backend
pytest tests/test_session_resolution_memory.py tests/test_synthesis.py tests/test_api_chat.py -q
cd ../frontend
npm run test -- src/lib/chat-stream-client.test.ts
npx tsc --noEmit --pretty false --incremental false
```

- Docs:
  - Update `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
  - Update the citation contract in `AGENTS.md`.
- Out of scope: Claim-level citation entailment, covered by EKR-007

### EKR-007: Remove unsupported citation fallbacks

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-006
- Primary targets:
  - `backend/app/agents/synthesis.py`
  - `backend/app/agents/verify.py`
  - `backend/app/eval/metrics.py`
  - `backend/data/golden_eval_cases.json`
  - `backend/tests/test_synthesis_grounding.py`
- Problem: Parse fallback and no-citation fallback can attach top retrieved chunks without proving that they support the answer.
- Implement:
  - Remove automatic citation attachment when the model returns no valid citation IDs.
  - Return insufficient evidence or use the existing bounded retry path when citations are required.
  - Stop assigning confidence from answer length.
  - Add deterministic evaluation for citation validity, citation presence, and unsupported-answer abstention.
- Acceptance criteria:
  - A substantive answer with no valid citation IDs does not receive synthetic citations.
  - Unknown citation IDs are rejected and cannot satisfy the citation requirement.
  - Insufficient evidence produces an abstention with zero or explicitly low confidence.
  - Existing cited answers retain their source cards.
  - Golden evaluation reports citation-validity and abstention results.
- Required verification:

```bash
cd backend
pytest tests/test_synthesis_grounding.py tests/test_synthesis_streaming.py -q
python scripts/run_golden_eval.py --help
```

- Docs:
  - Update `docs/RAG_TUNING.md`.
  - Record the confidence contract in `docs/engineering/issues.md`.
- Out of scope: Statistical confidence calibration from production feedback

### EKR-008: Add a durable incident-memory projection outbox

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-006
- Primary targets:
  - `backend/app/api/incident_memory.py`
  - `backend/app/models/db.py`
  - `backend/app/background/tasks`
  - `backend/alembic/versions`
  - `backend/tests/test_incident_projection_outbox.py`
- Problem: Approval commits PostgreSQL before Qdrant and Neo4j projection. A vector failure can leave an approved resolution marked resolved but absent from memory.
- Implement:
  - Write the approved resolution and an outbox record in one PostgreSQL transaction.
  - Process the outbox with an idempotent background task.
  - Record pending, running, indexed, and failed states with attempt count and last error.
  - Set `session.in_memory` only after the Qdrant write succeeds.
  - Keep Neo4j projection retryable and rebuildable.
- Acceptance criteria:
  - Approval returns a pending projection state without claiming that indexing succeeded.
  - Qdrant failure leaves a retryable outbox record.
  - Retrying the same record creates no duplicate resolution or vector identity.
  - Successful processing marks the session in memory.
  - Operators can inspect failed projection state without reading logs.
- Required verification:

```bash
cd backend
pytest tests/test_incident_projection_outbox.py tests/test_session_resolution_memory.py -q
alembic upgrade head
```

- Docs:
  - Update `docs/migrations.md`.
  - Update `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
  - Add retry and recovery steps to the relevant operations doc.
- Out of scope: Distributed transactions across PostgreSQL, Qdrant, and Neo4j

## Wave 2: Knowledge discovery

### EKR-009: Add a tenant-safe evidence search API

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-002, EKR-005
- Primary targets:
  - `backend/app/api/search.py`
  - `backend/app/main.py`
  - `backend/app/models/schemas.py`
  - `backend/app/vectordb/search.py`
  - `backend/tests/test_search_api.py`
- Problem: The web application has no dedicated evidence-search contract. Users must ask chat or use MCP.
- Implement:
  - Add `GET /api/search` for retrieved evidence without synthesis.
  - Require scoped tenant access. Support optional project, source type, source name, actor, and updated-time filters.
  - Return score, snippet, source identity, source URL, tenant/project labels, timestamps, and citation metadata.
  - Add bounded pagination with a stable contract.
- Acceptance criteria:
  - Scoped search returns only authorized tenant and project evidence.
  - Cross-tenant and foreign-project requests fail closed.
  - Filters combine without widening scope.
  - Empty results return a valid empty page.
  - Result count and page size have configured upper bounds.
- Required verification:

```bash
cd backend
pytest tests/test_search_api.py -q
pytest tests/test_vector_search.py -q
```

- Docs:
  - Add the endpoint contract to `AGENTS.md`.
  - Update the API domain documentation.
- Out of scope: LLM synthesis and web search

### EKR-010: Build the search and evidence explorer UI

- Priority: `P2`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-009
- Primary targets:
  - `frontend/src/components/layout/sidebar.tsx`
  - `frontend/src/app/dashboard/search/page.tsx`
  - `frontend/src/lib/api-client.ts`
  - `frontend/src/app/dashboard/search/page.test.tsx`
  - `frontend/e2e`
- Problem: The visible Search button has no behavior. The documents page lists ingestion jobs rather than searchable evidence.
- Implement:
  - Route Search to `/dashboard/search`.
  - Add query, project, source-type, and updated-time filters.
  - Render source, snippet, relevance, freshness, tenant/project, and open-source actions.
  - Preserve the current tenant/project context.
  - Provide loading, empty, error, and pagination states.
- Acceptance criteria:
  - Search submits through the authenticated API client.
  - Filter changes never remove tenant or project scope.
  - Result links use the existing protected source routes.
  - Keyboard navigation and accessible labels cover the primary flow.
  - The inactive sidebar button no longer exists.
- Required verification:

```bash
cd frontend
npm run test -- src/app/dashboard/search/page.test.tsx src/lib/api-client.auth.test.ts
npx tsc --noEmit --pretty false --incremental false
npm run build
```

- Conditional verification:

```bash
cd frontend
npm run test:e2e -- --grep "evidence search"
```

- Docs:
  - Update `AGENTS.md` frontend navigation notes.
- Out of scope: Page authoring and saved search alerts

### EKR-011: Add incident-memory lifecycle APIs

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-008
- Primary targets:
  - `backend/app/models/db.py`
  - `backend/app/api/incident_memory.py`
  - `backend/alembic/versions`
  - `backend/tests/test_incident_memory_lifecycle.py`
- Problem: Approved resolutions have no explicit active, superseded, archived, or rejected lifecycle.
- Implement:
  - Add lifecycle status, version, supersedes ID, archived metadata, and change reason.
  - Add list, detail, supersede, and archive endpoints.
  - Restrict lifecycle changes to curator or admin.
  - Remove archived resolutions from default retrieval while retaining audit history.
- Acceptance criteria:
  - List and detail endpoints enforce tenant and project scope.
  - Superseding creates a new version and closes the older active version.
  - Archiving removes the resolution from default retrieval.
  - Historical records remain available to authorized governance views.
  - Concurrent lifecycle updates fail with a conflict instead of silently overwriting.
- Required verification:

```bash
cd backend
pytest tests/test_incident_memory_lifecycle.py -q
pytest tests/test_session_resolution_memory.py -q
alembic upgrade head
```

- Docs:
  - Update `docs/migrations.md`.
  - Update `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
- Out of scope: Editing source-system tickets

### EKR-012: Build the incident-memory library UI

- Priority: `P2`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-011
- Primary targets:
  - `frontend/src/app/dashboard/memory/page.tsx`
  - `frontend/src/components/layout/sidebar.tsx`
  - `frontend/src/lib/api-client.ts`
  - `frontend/src/app/dashboard/memory/page.test.tsx`
- Problem: Approved resolutions are retrievable through chat but lack a dedicated curation and inspection surface.
- Implement:
  - Add an Incident Memory page with list, filters, detail, evidence, approver, lifecycle, and version history.
  - Add curator actions for supersede and archive.
  - Show projection status from EKR-008.
- Acceptance criteria:
  - Members can view authorized active memory.
  - Curator actions appear only for authorized roles.
  - Evidence links and citations preserve tenant/project context.
  - Pending or failed projection state is visible.
  - Lifecycle mutations update the page without losing filters.
- Required verification:

```bash
cd frontend
npm run test -- src/app/dashboard/memory/page.test.tsx
npx tsc --noEmit --pretty false --incremental false
npm run build
```

- Docs:
  - Update the frontend navigation notes in `AGENTS.md`.
- Out of scope: Replacing Jira or Azure DevOps incident records

### EKR-013: Expose incident relationships and temporal context

- Priority: `P2`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-006, EKR-011
- Primary targets:
  - `docs/architecture/ADR-0004-context-graph-projection.md`
  - `backend/app/context_graph/search.py`
  - `backend/app/api/incident_memory.py`
  - `frontend/src/components/chat`
  - `backend/tests/test_context_graph_api.py`
  - `frontend/src/components/chat/context-relationships.test.tsx`
- Problem: The graph improves retrieval, but users see only a linked-result count. The `as_of` capability is not available through a supported product contract.
- Implement:
  - Amend ADR-0004 before adding a product-facing relationship view.
  - Add an incident-scoped relationship endpoint. Do not expose arbitrary Cypher.
  - Return typed nodes, typed edges, authority, validity interval, provenance chunk ID, and current status.
  - Support an optional bounded `as_of` timestamp.
  - Add a relationship panel from chat citations and incident-memory detail.
- Acceptance criteria:
  - Every graph response enforces tenant and project scope.
  - A foreign seed returns no graph data.
  - `as_of` excludes relationships outside their validity interval.
  - The UI distinguishes current, historical, approved, and connector-derived relationships.
  - Every evidence relationship links back to Qdrant-backed citation data.
- Required verification:

```bash
cd backend
pytest tests/test_context_graph_api.py tests/test_context_graph_store.py -q
cd ../frontend
npm run test -- src/components/chat/context-relationships.test.tsx
npx tsc --noEmit --pretty false --incremental false
```

- Docs:
  - Update ADR-0004 and `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
- Out of scope: Global business graph, model-generated Cypher, graph editing, and Neo4j as a citation source

## Wave 3: Enterprise governance

### EKR-014: Define project-level authorization

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-002
- Primary targets:
  - `docs/architecture`
  - `docs/PROBLEM_STATEMENT.md`
  - `docs/engineering/issues.md`
- Problem: Tenant membership currently grants access to every project in that tenant. Enterprise customer and business-unit separation needs an explicit project authorization model.
- Implement:
  - Write an ADR that defines project membership, project roles, inherited tenant-admin access, API-key scope, connector ownership, and background-job checks.
  - Define migration behavior for existing memberships.
  - Define `403` and `404` behavior without leaking project existence.
  - Produce acceptance criteria and a rollout plan for EKR-015.
- Acceptance criteria:
  - The ADR names the canonical authorization records and evaluation order.
  - The ADR covers JWT, API key, MCP, chat, documents, connectors, briefings, automations, graph, and background jobs.
  - Existing tenant admins retain a documented recovery path.
  - No production authorization code changes in this task.
- Required verification:

```bash
python scripts/factory/check_gate.py --run-id <run_id> --phase validate
git diff --check
```

- Docs:
  - The ADR is the deliverable.
- Out of scope: Production authorization code

### EKR-015: Enforce project-level authorization

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-014
- Primary targets:
  - `backend/app/models/db.py`
  - `backend/app/security`
  - `backend/app/api`
  - `backend/app/mcp`
  - `backend/alembic/versions`
  - `backend/tests/test_project_authorization.py`
- Problem: Project IDs organize evidence but do not form an authorization boundary.
- Implement:
  - Implement the accepted EKR-014 ADR.
  - Centralize project authorization in one dependency or service.
  - Recheck authorization in background tasks.
  - Apply the same policy to JWT, API key, MCP, documents, chat, connectors, briefings, automations, and graph queries.
- Acceptance criteria:
  - A tenant member sees only assigned projects.
  - Tenant admins follow the ADR’s documented inheritance rule.
  - Project-scoped API keys cannot access sibling projects.
  - Removing membership blocks new reads and background writes.
  - Cross-project tests cover every scoped surface named in the ADR.
- Required verification:

```bash
cd backend
pytest tests/test_project_authorization.py -q
pytest tests/test_tenant_isolation.py tests/test_api_keys.py tests/test_mcp_auth.py -q
alembic upgrade head
```

- Docs:
  - Update `docs/migrations.md`, `AGENTS.md`, and the accepted authorization ADR.
- Out of scope: Attribute-based policies beyond the accepted ADR

### EKR-016: Add a durable governance audit ledger

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-002
- Primary targets:
  - `backend/app/models/db.py`
  - `backend/app/audit`
  - `backend/app/api`
  - `backend/alembic/versions`
  - `backend/tests/test_audit_ledger.py`
- Problem: Structured logs record requests, but governance-sensitive actions do not create a durable actor, action, target, and outcome record.
- Implement:
  - Add an append-only audit event model and writer.
  - Record tenant membership and role changes, API-key lifecycle, connector mutations, ingestion deletion, automation approval, incident-memory lifecycle, and governance reads.
  - Store actor, action, target type and ID, tenant/project, timestamp, outcome, request ID, and bounded metadata.
  - Prevent secrets, tokens, full prompts, and document content from entering audit metadata.
  - Add a tenant-admin query endpoint with bounded pagination.
- Acceptance criteria:
  - Every named sensitive action writes one audit event on success and one on denied or failed mutation where practical.
  - Audit writes cannot leak provider credentials or API-key secrets.
  - Tenant admins cannot query another tenant’s events.
  - Application code cannot update or delete audit rows through the normal service.
- Required verification:

```bash
cd backend
pytest tests/test_audit_ledger.py -q
pytest tests/test_api_keys.py tests/test_api_connectors.py tests/test_api_rbac.py -q
alembic upgrade head
```

- Docs:
  - Create or update the audit operations and retention documentation.
  - Update `docs/migrations.md`.
- Out of scope: External security information and event management export

### EKR-017: Add retention and deletion workflows

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-008, EKR-011, EKR-016
- Primary targets:
  - `backend/app/governance`
  - `backend/app/storage`
  - `backend/app/vectordb`
  - `backend/app/context_graph`
  - `backend/app/api/sessions.py`
  - `backend/app/api/connectors.py`
  - `backend/tests/test_governed_deletion.py`
- Problem: Session, connector, indexed evidence, attachment, incident-memory, and graph deletion do not share one governed lifecycle.
- Implement:
  - Define retention policy records and legal-hold behavior.
  - Add idempotent deletion jobs across PostgreSQL, Qdrant, Neo4j projection, and local storage.
  - Revoke provider credentials where the provider supports revocation.
  - Record deletion progress and terminal failures.
  - Write audit events for request, hold, execution, failure, and completion.
- Acceptance criteria:
  - Session deletion removes messages and attachments.
  - Connector deletion removes indexed connector content and closes graph facts.
  - Archived incident memory follows the configured retention policy.
  - Legal hold blocks deletion and records the denied action.
  - Retrying a partial deletion completes remaining stores without corrupting completed work.
- Required verification:

```bash
cd backend
pytest tests/test_governed_deletion.py -q
pytest tests/test_api_sessions.py tests/test_api_connectors.py tests/test_context_graph_store.py -q
```

- Docs:
  - Add a retention and deletion operations guide.
  - Update `docs/CONNECTOR_EXTENSION.md` and `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
- Out of scope: Legal advice and provider-specific guarantees that cannot be verified

## Wave 4: Production operations

### EKR-018: Make deployment verification consume readiness

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: none
- Primary targets:
  - `docker-compose.prod.yml`
  - `scripts/verify-prod.sh`
  - `scripts/deploy-prod.sh`
  - `backend/tests/test_deployment_contract.py`
- Problem: Deployment health checks consume `/health` process liveness. Required dependency or production-configuration failures may not stop promotion.
- Implement:
  - Use `/health/ready` for deployment promotion and traffic readiness.
  - Keep `/health/live` for process restart decisions.
  - Run readiness verification whether Neo4j is enabled or disabled.
  - Add a deterministic deployment-contract test.
- Acceptance criteria:
  - Postgres, Qdrant, required Redis, or insecure production config failure blocks verification.
  - Disabled optional Neo4j does not block readiness.
  - Enabled unavailable Neo4j blocks readiness while chat remains fail-soft after startup.
  - Restart checks do not restart a healthy process because a dependency is unavailable.
- Required verification:

```bash
cd backend
pytest tests/test_health.py tests/test_deployment_contract.py -q
cd ..
bash -n scripts/verify-prod.sh scripts/deploy-prod.sh
```

- Docs:
  - Update `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`.
- Out of scope: Multi-region traffic routing

### EKR-019: Make Alembic the production schema owner

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: none
- Primary targets:
  - `backend/app/models/db.py`
  - `backend/alembic`
  - `scripts/run-prod-service.sh`
  - `.github/workflows/ci.yml`
  - `backend/tests/test_migrations.py`
- Problem: Production startup runs runtime schema creation and patch functions before Alembic. Two mechanisms own schema mutation.
- Implement:
  - Move remaining production schema changes into Alembic revisions.
  - Limit `create_all()` and `_ensure_*` compatibility paths to explicit local or test bootstrap.
  - Fail production startup when the database revision does not match the required head.
  - Add fresh-database and previous-head upgrade tests.
- Acceptance criteria:
  - Production startup performs no unversioned schema mutation.
  - A fresh PostgreSQL database migrates to head.
  - A supported previous revision upgrades to head.
  - Startup reports a clear error for an outdated or divergent revision.
  - Local test bootstrap behavior remains documented.
- Required verification:

```bash
cd backend
pytest tests/test_migrations.py -q
alembic upgrade head
alembic current
```

- Docs:
  - Update `docs/migrations.md` and `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`.
- Out of scope: Automatic downgrade during application rollback

### EKR-020: Add off-host backup and restore validation

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-019
- Primary targets:
  - `scripts/backup-prod.sh`
  - `scripts/restore-prod.sh`
  - `scripts/verify-prod.sh`
  - `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`
  - `backend/tests/test_backup_contract.py`
- Problem: Default backups live on the production host, and PostgreSQL, Qdrant, and uploads are captured at different logical times.
- Implement:
  - Support an encrypted off-host backup destination.
  - Add a backup manifest with checksums, schema revision, collection identity, upload archive identity, and a shared backup watermark.
  - Add retention and failed-backup reporting.
  - Add a restore-drill command that targets a non-production environment and verifies readiness plus retrievable evidence.
- Acceptance criteria:
  - Backup fails if any required store or manifest step fails.
  - The manifest detects missing or modified artifacts.
  - Restore refuses an incompatible or incomplete backup.
  - A documented drill restores to another environment and verifies one PostgreSQL record, one Qdrant evidence item, and one stored source.
  - The default destination is not the production data disk.
- Required verification:

```bash
cd backend
pytest tests/test_backup_contract.py -q
cd ..
bash -n scripts/backup-prod.sh scripts/restore-prod.sh scripts/verify-prod.sh
```

- Manual verification:
  - Run the documented destructive restore drill only against an isolated non-production target.
  - Record the backup manifest ID and drill result in the validation report.
- Docs:
  - Update `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`.
- Out of scope: Declaring recovery point or recovery time objectives without measured restore evidence

## Existing backlog items that remain authoritative

Do not create duplicate tasks for these items:

- `STAB-011`: Chat streaming and session failure visibility
- `STAB-013`: CI expansion, Python runtime alignment, migration smoke, Qdrant-sensitive coverage, and frontend production gates
- `STAB-014`: Redis-backed multi-worker rate limiting

Track their status in [`STABILITY_HARDENING_BACKLOG.md`](./STABILITY_HARDENING_BACKLOG.md). When an EKR task depends on one of them, add the STAB ID to the EKR dependency field before claiming it.

## Independent validation record

Append this block to the progress log when an item reaches a terminal state:

```text
### YYYY-MM-DD: EKR-NNN

- Status: done | blocked | deferred
- Factory run: YYYYMMDD-slug
- Implementer:
- Reviewer:
- Validator:
- Changed files:
- Red evidence:
- Required commands:
  - command -> exit code and result
- Additional commands:
- Docs updated:
- Follow-up risks:
```

## Progress log

### 2026-11-09: Backlog created

- Status: `done`
- Summary:
  - Converted the enterprise knowledge review into 20 dependency-ordered implementation slices.
  - Kept authored content and external workflow in systems of record.
  - Kept the graph incident-scoped and Qdrant-backed.
  - Referenced STAB-011, STAB-013, and STAB-014 instead of duplicating them.
- Verification:
  - Reviewed task targets against the current backend, frontend, graph, connector, factory, and operations structure.
  - No production code or runtime behavior changed.

### 2026-11-16: P0 planning

- Status: `done`
- Summary:
  - Explored EKR-002 through EKR-005 against current code. Added the extra scope found to each item.
  - Recorded decisions: per-scope cursors and periodic snapshots (EKR-004), `404` for foreign projects (EKR-002), history-only legacy attachment URLs (EKR-003).
  - Order: finish EKR-001, then EKR-004 and EKR-005, then EKR-002, then EKR-003.

### 2026-11-16: EKR-001

- Status: `in_progress` (implementation complete and committed; independent validation pending)
- Factory run: `20261109-ekr-001`
- Changed files: `backend/app/api/auth.py`, `backend/app/security/membership.py`, `backend/tests/test_api_auth.py`, `docs/OIDC_SSO.md`, `AGENTS.md`, `docs/engineering/issues.md`
- Required commands:
  - `pytest tests/test_api_auth.py -q` -> exit 0, 14 passed
- Docs updated: `docs/OIDC_SSO.md`, `AGENTS.md`, `docs/engineering/issues.md`
- Follow-up risks: E2E scripts that fall back to login on `409` fail when the tenant exists but the script user does not.

