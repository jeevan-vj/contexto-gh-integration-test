# Adapt OpenBot’s memory, agent harness and connector patterns to Contexto

Status: 2026-12-22. OB-01 and OB-02 have local changes and focused evidence. Release verification remains open. OB-03 through OB-05 remain proposals.

## Implementation record

- **OB-01:** The pre-change test returned 15 hits instead of two. `backend/app/agents/retrieval.py` now validates the writer’s canonical identity fields and checks eligible session IDs with one database query. A tenant-wide task can back a project session, but the session must match the exact requested project, including null. General vector, activity and source-name searches exclude task memory. On a database error, omit task memory and continue with scoped documents.
- **Live recall:** A temporary synthetic probe used isolated Postgres on 5433 and Qdrant on 6334, deterministic embeddings and a stub summary. The vector search returned one raw hit in each state. Contexto admitted the teammate’s summary, then returned zero after moving the session during summarization, detaching it and deleting it. The probe verified fixture cleanup. This is a data-path test, not a measure of model answer quality.
- **OB-02:** `backend/tests/test_provider_context_contract.py` records serialized HTTP requests on loopback. It covers rebuilt clients, streaming and non-streaming, verification retry, provider failure and reattachment. A higher-scoring stale summary, foreign result, interrupted and failed responses and a synthetic connector secret must stay out. The fixture substitutes search results and nonessential graph stages, so it does not certify live connector credentials or all model adapters.
- **Comparison:** OpenBot rechecks reviewed personal memory against grants. Contexto rechecks current task membership while retaining authorized teammate access under ADR-0007. Both use provider-boundary tests. Contexto keeps persona text and evidence in the untrusted user payload, not the privileged system prompt. No cross-product answer-quality score follows from these tests.
- **Limits:** A source moved away and back can still match an old vector. No physical purge, revision migration, private notes, action grants or new publication path ships here. Do not promote the slice until outstanding verification gates pass.
- **ShopMax citation check (2026-12-22):** In development session 21, both completed answers cited `SHOP-2201-resolved-pool-exhaustion.md`. All eight inline IDs (distinct per answer) matched chunks among the 62 indexed in that project. Only 1/4 and 2/4 matched the respective saved citation lists. Index membership does not prove retrieval or claim support. The browser test passed despite that gap. It exercised project chat with auth disabled, not task access.
- **Release criterion:** Replay a case with more evidence than the citation limit. For each completed answer, every visible evidence reference must resolve to a saved citation from that turn’s scoped retrieval, including after reload. Check that each cited passage supports its claim. Fail on an unknown ID or a mismatch even if the expected incident appears elsewhere. Do not resolve missing references by searching the entire index.

Keep Contexto’s incident retrieval graph and connector framework. Borrow three patterns from OpenBot: check recalled records against current authority, test the actual request sent to the model, and separate connecting an account from granting an action. Start with task memory correctness. An operator should be able to resume a case, see why Contexto trusts a claim and review a proposed action without choosing an agent.

## What the reference implementation establishes

The review covers OpenBot revision `099b0f9`. The links below pin the inspected files. Observations describe its documentation and regression tests, not a live deployment.

1. **Conversation continuity.** OpenBot’s server restores a thread from CopilotKit Intelligence and supplies its messages, standing role and tool guidance on each run. A fresh agent process need not remember a previous request. Its [shared harness contract](https://github.com/CopilotKit/OpenBot/blob/099b0f961dede5a2e9f35f37f60bac871e0de106/shared/harness_contract.py) checks the request at a local stand-in for the provider. The [Strands test](https://github.com/CopilotKit/OpenBot/blob/099b0f961dede5a2e9f35f37f60bac871e0de106/agent-strands/tests/test_conversation_contract.py) exercises the agent endpoint, not only its prompt builder.
2. **Personal memory.** In the [team memory design](https://github.com/CopilotKit/OpenBot/blob/099b0f961dede5a2e9f35f37f60bac871e0de106/docs/architecture.md#personal-memory), OpenBot tracks provenance, review state, originating bot and source. Storage and recall depend on deployment entitlements. Imported and inferred memories await confirmation. OpenBot reapplies visibility after recall, including whether the bot still holds the source app. Its [memory contract test](https://github.com/CopilotKit/OpenBot/blob/099b0f961dede5a2e9f35f37f60bac871e0de106/agent-claude-sdk/tests/test_memory_is_data.py) distinguishes remembered text from privileged instructions.
3. **Knowledge.** The [tenant package](https://github.com/CopilotKit/OpenBot/blob/099b0f961dede5a2e9f35f37f60bac871e0de106/docs/architecture.md#tenant-package-and-knowledge) validates Drive and OneDrive declarations in `knowledge.yaml` but explicitly says nothing reads them yet. Do not infer a working ingestion, citation or deletion pipeline from that file. [Automatic learning](https://github.com/CopilotKit/OpenBot/blob/099b0f961dede5a2e9f35f37f60bac871e0de106/docs/automatic-learning.md) is a separate, entitlement-dependent capability. Neither replaces incident evidence.
4. **Agent harness.** A harness adapts the server’s run request to an agent framework and model provider. OpenBot [tests instruction delivery](https://github.com/CopilotKit/OpenBot/blob/099b0f961dede5a2e9f35f37f60bac871e0de106/docs/agent-frameworks.md) on initial and resumed turns. Its [gateway](https://github.com/CopilotKit/OpenBot/blob/099b0f961dede5a2e9f35f37f60bac871e0de106/docs/architecture.md#mcp-and-skills) governs tool use. Offering fewer tools to the model is a prompt optimization, not permission enforcement.
5. **Connector integration.** OpenBot supports direct integrations and brokers. Its [Google Drive example](https://github.com/CopilotKit/OpenBot/blob/099b0f961dede5a2e9f35f37f60bac871e0de106/docs/plugins/google-drive.md) describes a read-only REST connector using the requesting person’s account, retained for existing installations. The [Composio integration](https://github.com/CopilotKit/OpenBot/blob/099b0f961dede5a2e9f35f37f60bac871e0de106/docs/plugins/composio.md) separates deployment setup, admin app enablement, action grants and personal or shared accounts. A [bot’s role grants no permissions](https://github.com/CopilotKit/OpenBot/blob/099b0f961dede5a2e9f35f37f60bac871e0de106/docs/coworkers.md#what-a-role-does-not-grant).

## Operator journey

Use a fictional checkout project for the first walkthrough.

1. An engineer opens a task and asks, “What did we try last time?” Contexto labels the earlier conversation as working context, links the approved incident separately and distinguishes a suggested workaround from a verified fix.
2. A teammate moves the earlier session to another task. The next retrieval must exclude the old summary even if the vector index still returns it. Do not claim to erase text already displayed in historical answers.
3. The engineer asks, “Remember that I prefer verified fixes first.” Preview the exact note, its owner and project. After confirmation, use it for presentation only. Another engineer on the same task can see shared task context but not this note.
4. The engineer asks, “Watch new checkout issues.” Show eligible repositories only. If no account is available, offer **Connect GitHub** or **Request administrator access** according to current permissions. Never ask for a token in chat.
5. Show the monitoring scope and destination before confirmation. A matching event produces one cited result in the originating conversation. Publication requires a separate review of the exact comment. A disconnected account disables the action even if the card is still open.

## Data boundaries

```mermaid
flowchart TD
    U[Authenticated project request] --> C[Resolve current scope and session]
    C --> H[Completed conversation history]
    C --> N[Confirmed private preferences]
    C --> R[Existing graph and scoped retrieve]
    S[Connector sync] --> I[Existing ingestion and evidence index]
    I --> R
    R --> V[Recheck source and task eligibility]
    V --> F[Rank evidence and label provenance]
    H --> M[Bounded model input]
    N --> M
    F --> M
    M --> A[Cited guidance and unknowns]
    A --> D[Optional draft]
    D --> P[Human approval and current action checks]
    P --> W[Connector writer]
```

The diagram shows data dependencies, not new graph nodes. Private preferences and history cannot supply evidence IDs. No connector response can invoke a tool or authorize a write. All knowledge requests continue through `retrieve`.

- **Conversation history:** Postgres `ChatSession` and `ChatMessageDB` remain canonical. Use the authorized session’s completed history within the existing context budget. Omit failed, interrupted and streaming answers. Reattach via [ADR-0006](architecture/ADR-0006-chat-run-decoupled-from-response.md) rather than starting a duplicate run.
- **Task memory:** Preserve [ADR-0007](architecture/ADR-0007-task-scoped-conversation-memory.md). One replaceable `conversation_memory` chunk per task-bound session, shared within the authorized task scope. No owner-only filter on this shared path. Never admit it through a general project query.
- **Private notes:** Follow [proposed ADR-0008](architecture/ADR-0008-conversational-automation-bots.md). Owner, project and bot restrictions apply independently of team membership. Store explicit confirmed preferences in Postgres, not the evidence index. Keep pending, rejected and removed notes out of model input. No cross-project global memory.
- **Institutional knowledge:** Postgres owns resolutions and source metadata. Qdrant indexes evidence. Neo4j remains a rebuildable projection. Rank approved resolutions above equally similar task summaries. Label prior discussion, approved guidance, applied changes and verified results separately. Report missing or conflicting evidence.
- **Procedures:** A reviewed runbook can guide an investigation. A generated summary cannot silently become a runbook, a verified outcome, a standing instruction or a connector grant. Defer automatic learning.

## Delivery sequence

Use the work labels below for planning, not as new BOT acceptance IDs. Existing BOT references identify dependencies, not completed coverage. Before changing behavior, agree on the slice, record its acceptance tests in the relevant ADR or domain spec, and update the verification matrix when adding BOT criteria. Keep each slice independently reversible.

### OB-01: Validate task recall against current records

**Problem:** `backend/app/api/sessions.py` permits task reassignment, detachment and deletion. `backend/app/ingestion/chat_ingest.py` writes summaries asynchronously. `_search_task_conversation_memory` in `backend/app/agents/retrieval.py` currently requests task-filtered candidates and applies a tenant check. An index hit alone does not establish that the originating session still belongs to the requested task. Reproduce this with a stale fixture before treating it as a confirmed runtime defect.

**Contract:** Add a scoped eligibility check between dedicated candidate retrieval and ranking. Input: trusted tenant, exact project including null, active task and candidate payloads. Output: the eligible subset in original order. No public API change.

1. Verify the actual indexed representation of `source_type`, `source_name`, `tenant_id`, `project_id`, `task_id` and `session_id`. Normalize only documented encodings. Reject malformed, missing or contradictory identities. Distinguish a null project from an unrestricted project query.
2. Batch-load candidate sessions and their task with tenant, project and task predicates. Check current assignment using canonical records. Never query per hit or accept an identity from the prompt. Do not require the original author to be the requesting teammate.
3. Exclude invalid candidates before reranking, synthesis, citation assembly and logging. If the eligibility lookup fails, omit only optional task memory and retain ordinary authorized evidence. Never fall back to a broader memory query. Emit a reason and count, not message content.
4. Treat physical retirement of obsolete vectors as separate maintenance. A session moved away and back can match its old identifiers. If the product requires invalidation across that round trip, introduce a membership revision checked at read and write time in a separate migration. Do not claim the initial check solves this case.

**Acceptance:** In `backend/tests/test_task_conversation_memory.py`, seed one valid teammate summary and stale moved, detached, deleted, foreign-project, foreign-tenant and malformed hits in the same response. Only the valid hit survives. Prove one bounded lookup, safe database failure, no query for untasked or generic chat, and unchanged approved-resolution ranking. Repeat against isolated dev Qdrant with a delayed summary writer. Confirm the rejected marker is absent from both model input and citations.

### OB-02: Test the runtime harness at the provider boundary

**Problem:** A prompt-builder test can pass while a downstream adapter drops history, duplicates persona instructions or promotes remembered content into instructions. A verification skill runs checks; it is not the agent runtime.

**Contract:** Exercise the existing `backend/app/api/chat.py`, `chat_persistence.py`, `app/llm/factory.py` and `app/agents/synthesis.py` path with a local recording provider and synthetic markers. Capture the final serialized request in test memory, not customer logs. Use the existing provider interfaces and graph. Do not add another agent framework.

- Use distinct markers for standing instructions, completed history, current question, allowed task summary, authorized document, foreign result, interrupted output and connector secret. Include a document that contains instruction-like text.
- Test a fresh process or rebuilt client on turn two, a retry after verification, streaming and non-streaming responses, a provider error and a disconnect with replay. Check each request by its stage. Do not assume every graph call needs the same context.
- **Acceptance:** In the synthesis request, the current question and applicable standing instructions appear once. A history marker within budget survives restart. Memory and connector text remain quoted data, never privileged instructions. Forbidden markers are absent. Reattach does not trigger a second provider call for the same running turn. Each turn has one terminal outcome. Only completed turns contribute to subsequent history.
- Run recorded contract tests in CI before a live local-model evaluation. Report adapter transport failures separately from answer quality. Never send synthetic test secrets to an external provider.

### OB-03: Introduce explicit private memory after workspace identity

Depends on BOT-001, BOT-004 and approval of ADR-0008. Deliver with BOT-010, not as a second memory service.

**Contract:** Use the proposed `PrivateNote` and typed proposal records. Resolve reads from the authenticated workspace. A note has an owner, tenant, project, bot, purpose, text, origin, active state and revision. Only an explicit confirmation of the displayed revision activates it. Keep audit metadata separate from text. Recheck eligibility when composing a new request, including after restart. Do not import connector data into private memory in this slice.

**Acceptance:** Test pending, accepted, corrected, removed and stale revisions. Confirm the next saved-note context reflects the current revision only. Test a second owner, project and sibling specialist. Existing transcripts may retain old text, but no removed note returns through the saved-note path. Assert zero private-note writes to Qdrant. Reuse AC-4.05 and AC-4.06.

### OB-04: Separate connector ingestion, account authority and actions

Start with GitHub `issues/opened`. Use [the connector framework](CONNECTOR_FRAMEWORK_SPEC.md) and [extension guide](CONNECTOR_EXTENSION.md). Do not replace working syncers with a broker. Propose an integration ADR before adding grants, new credential ownership or live actions.

```mermaid
sequenceDiagram
    actor Operator
    participant Chat as Contexto
    participant Policy as Server policy
    participant Connector as Connector instance
    participant Graph as Scoped graph
    Operator->>Chat: Watch checkout issues
    Chat->>Policy: Resolve current actor, project and capabilities
    Policy->>Connector: Check active account and repository scope
    alt Missing grant or account
        Policy-->>Chat: Explain what is missing and allowed next steps
    else Eligible
        Policy-->>Chat: Return scoped choices and action IDs
        Chat-->>Operator: Preview trigger, destination and limits
        Operator->>Chat: Confirm monitoring
        Chat->>Policy: Recheck and save once
        Connector->>Policy: Verified matching event
        Policy->>Graph: Run scoped investigation
        Graph-->>Chat: Cited result or evidence gap
    end
```

**Three separate paths:**

1. **Sync:** Existing connector workers ingest using stable ID-based source names, scoped checkpoints and complete-listing deletion rules. Keep credentials in the existing encrypted connector path. Never put credentials in a prompt, model tool schema, event card or debug trace.
2. **Discovery and monitoring:** The server intersects deployment enablement, current caller access, project, active instance, resource scope and explicit action grants. Resolve the credential owner separately. A shared sync credential does not grant the caller personal write authority. Return only authorized choices. Treat provider availability, user connection, app enablement and permission denial as different states.
3. **Publication:** A separate server handler accepts an approved draft reference, never arbitrary model-supplied destination or credentials. Recheck current permission, issue snapshot, evidence eligibility, pause state and delivery status. Persist the provider comment ID. Reconcile uncertain outcomes before retrying. Follow BOT-008 and BOT-009.

**Proposed interface:** a server-side capability resolver takes authenticated actor, workspace, connector instance, resource and operation. Return `state`, `allowed_actions`, `reason_code` and `revision`. States: `ready`, `connection_required`, `admin_required`, `paused`, `unavailable`. Hide foreign objects entirely. Derive review-card choices from the same policy. Reevaluate every submitted action independently of the rendered card. Do not expose live provider search as a new evidence route.

**Revocation decision before rollout:** establish whether each indexed source is project-shared or requires per-person upstream access. Do not ingest personal-only documents into a shared project index without enforceable document-level authorization. If current visibility cannot be established, exclude the content. Account disconnection blocks new actions immediately. Define retention and revocation of prior indexed content separately from sync deletion. Do not prune because a provider returned a partial listing.

**Acceptance:** Test two people with different repositories, a disabled instance, revoked grant after preview, provider outage, duplicate webhook and queued work after pause. No unauthorized option, credential, evidence or external call appears. A successful save followed by a failed first run displays “Saved, first run failed” and retries only the run. A failed save leaves the preview editable. Test both worker and fallback paths.

### OB-05: Verify end to end before expanding providers

Use the same private owner, second authorized teammate, second project, second tenant, two repositories, known incident and conflicting document across the rehearsal. Use source-specific markers and a recording GitHub double. Reset state between scenarios.

1. Resume the checkout investigation after restarting the application. Compare retained context, actual provider input and citation IDs against the fixture manifest.
2. Move the old conversation to another task while a summary is pending. Repeat the question. Check absence of the old marker in eligible results, provider input, response and citations.
3. Confirm and remove a private preference. Ask the same factual question as a teammate. Evidence remains shared where authorized; preferences do not.
4. Configure monitoring, go offline, replay a delivery and reopen the origin. Expect one run and one result card. Verify that an evidence gap produces no eligible publication.
5. Revoke the connector grant after preview. Verify the server denies submission and the refreshed card no longer offers the action. Restore access, require fresh approval, simulate a timeout and prove no duplicate write.

Only after the GitHub pilot passes, repeat the capability contract with Jira. Keep existing Jira incident approval distinct from comment-only publication. Evaluate a broker only for a demonstrated connector gap, with explicit review of account custody, tenant isolation, offline deployment, audit and revocation.

## Verification and handoff

Follow the [verification strategy](verification/STRATEGY.md), [scenario thresholds](verification/SCENARIOS.md) and [factory contract](SOFTWARE_FACTORY.md). These commands are planned checks, not results.

- **Before implementation:** run `python3 scripts/verification/verify.py check` and `python3 scripts/verification/verify.py plan` against the intended base. Attach the relevant BOT IDs only for actual BOT changes. Put required root-relative commands in the factory checks file. Record the failing assertion before changing behavior.
- **First focused baseline:** from `backend`, run `pytest -q tests/test_task_conversation_memory.py tests/test_provider_context_contract.py tests/test_synthesis_streaming.py`. The deterministic AI suite includes both memory contracts. Prove the harness fails when a marker is missing, duplicated or placed in the wrong role.
- **Connector baseline:** from `backend`, run `pytest -q tests/test_api_automations.py tests/test_automation_dispatch.py tests/test_automation_runner.py`. Add policy and provider-double tests before extending the implementation. Unit tests do not prove real queue behavior.
- **Every changed slice:** run `/verify-slice`, full applicable suites and an independent validator on the final diff. Use only the isolated development stack on :3100 and :8100. Record exact commands, revision, fixture version, environment, outcome, skipped checks, evidence IDs and provider write counts. Retain no raw private conversation or credential in reports.
- **Release blockers:** any unauthorized disclosure, unsupported publication, duplicate send, missing required check or stale evidence blocks promotion. A green runner does not replace the uncoached operator walkthrough. Ship schema, migration, API and decision updates in the same slice that introduces the behavior.

**Next implementation handoff:** Resolve the outstanding regression checks and obtain an independent verdict. Review ADR-0008 and workspace identity and confirmation prerequisites before OB-03. Review the connector authority decision separately before OB-04.
