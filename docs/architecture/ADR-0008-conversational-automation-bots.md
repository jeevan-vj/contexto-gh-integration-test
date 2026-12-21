# ADR-0008: Conversational automation bots (control plane)

Status

Proposed

Date

2026-12-19

Revised 2026-12-21. Present one assistant called **Contexto**. Operators describe the outcome, review consequential changes and receive cited results in the same conversation. They never need to choose an agent, create a bot or understand how delegation works.

Start with the [operator walkthrough](#operator-walkthrough), then use the [implementation plan](#implementation-plan) and [acceptance criteria](#acceptance-criteria). All new records, routes and screens below are proposed contracts. The existing dashboard and ordinary chat remain available.

## Context

Operators configure automations through the dashboard or REST API. A GitHub webhook at `POST /api/webhooks/github` matches `Automation` rows and queues `_run_automation_core`, which invokes the agent graph. Operators cannot yet ask in chat: “When someone opens an issue in this repository, look for similar incidents and draft a comment with likely causes and verified fixes.”

Grok Bot’s details panel shows multiple routines under one named bot. Each routine displays its own instructions, schedule, next run, recent results and pause state. “Ask for changes” starts from the selected routine. One run reported a met stop condition. These observations describe the interface, not Grok’s internal architecture.

Contexto already has the routine and run records: `Automation` and `AutomationRun`. It lacks a named owner for related routines and conversations. The existing tenant or project `persona_prompt` controls tone, not ownership.

Three facts about the current chat graph shape this decision:

- The `agent_tools` node is hardcoded and read-only (`search_knowledge`, `get_document_chunks` in `backend/app/agents/agent_tools.py`). There is no LLM function-calling, no tool registry, and no write or action tool anywhere in the graph.
- Clarification is stateless. A node sets `needs_clarification`, routes to `clarify`, and the turn ends. There is no LangGraph `interrupt()`, no checkpointer, and no `thread_id`. The next turn resumes from `chat_history` keyed by `session_id`.
- All nine agent modes are read-only post-synthesis processors (`backend/app/agents/modes.py`). None take actions.

## Problem

Operators need to manage recurring work without giving the evidence graph permission to change configuration or post comments. Chat history can clarify intent, but it cannot prove authorization. The current runner checks `Automation.enabled` and connector tenancy, but it knows nothing about bot state or instructions. It can mark a run completed without establishing that the answer is fit to publish.

## Decision

### Operator walkthrough

**Story:** A support engineer wants to investigate checkout incidents and monitor new GitHub issues without learning an automation editor. Keep GitHub as the source of record. Contexto contributes tenant-scoped recall, cited guidance and a review step before any external write.

The following screens use fictional data. The first shows the target experience once execution ships. In phase 1, replace **Confirm monitoring** with **Save inactive** and explain that monitoring has not started.

```text
Contexto  /  Shop  /  Checkout             Chat    Activity    Memory

You       Watch new checkout issues and suggest fixes.
Contexto  I found two repositories in Checkout. Which should I watch?
          [shop/checkout-api]  [shop/checkout-web]

You       shop/checkout-api
┌─ Review monitoring ─────────────────────────────────────────────┐
│ Checkout · shop/checkout-api · Newly opened issues only        │
│ Compare past incidents. Cite fixes that the team verified.     │
│ Results: this conversation · No automatic GitHub comments      │
│ Details ▸  Trigger, instructions, mode and proposed state      │
│ [Confirm monitoring]   [Edit]   [Cancel]                       │
└────────────────────────────────────────────────────────────────┘
Contexto  Monitoring is active. Waiting for a new issue. [Manage]

          [Message Contexto…                                  ↑]
```

Ask only for missing facts. If there is one eligible repository, prefill it for review. If none exists, explain what is missing and link authorized operators to connector setup. Never request a token in chat. If the user requests several repositories, list the exact targets and require separate confirmations in the first release. Never silently expand a repository list.

```text
Contexto  /  Shop  /  Checkout             Chat    Activity (1)   Memory

┌─ Needs review · shop/checkout-api #432 ────────────────────────┐
│ Two similar incidents. A timeout is plausible, not confirmed. │
│ Verified previously: retry limit change [INC-18] [PR-74]      │
│ Unknown: whether this deployment includes that change.        │
│ [View investigation]   [Review draft]                         │
└───────────────────────────────────────────────────────────────┘

View investigation  /  Issue #432                 [Back to chat]
  Request    Compare symptoms with previous checkout incidents.
  Evidence   [INC-18] [PR-74]       Reviewed by: not yet reviewed
  Findings   Evidence, conflicting observations and unknowns
  Activity   Received → Investigated → Awaiting your review
  [Ask Contexto about this result]
```

**Review draft** appears only in phase 3 when publication is eligible. It opens the exact outgoing text, not the internal summary. “Ask Contexto about this result” returns to the origin with a removable run reference. Opening a detail view does not start work, grant approval or change the destination.

- **Chat** is the default. Keep the tenant and project visible. Show one voice, one composer and one result per investigation. Use a plain-language attribution such as “GitHub investigation” in details. Do not add a specialist picker or a sidebar entry per worker.
- **Activity** shows this owner’s work in this project. Group needs review, running, completed and failed results. Keep monitoring controls separate from execution outcomes: pausing monitoring does not erase past results. Group repeated outcomes visually without merging run IDs. Show “No activity yet” with a return to Chat when empty.
- **Memory** shows only authorized, inspectable records with source, scope and last change. Distinguish saved preferences, standing instructions and previous investigations. Offer correction or removal for private notes, a proposed edit for instructions and a source link for external evidence. Never imply that hiding a note deletes a GitHub issue or audit record.
- On narrow screens open details as a full view with **Back to chat**. On desktop use a side panel. Restore scroll, draft and keyboard focus on return. Announce status changes without stealing focus. Give each action a keyboard path and a text label. Never rely on color alone.

### Choose the smallest unit of work

Use one private primary `Bot` per `(tenant_id, project_id, created_by_user_id)`. Contexto is the same user-facing assistant across projects, not one shared memory pool. Switching projects starts or restores an isolated workspace. A project chat can ask ordinary questions without provisioning a specialist. Leave existing non-bot sessions unchanged.

```mermaid
flowchart TD
    U[Operator in project chat] --> P[Contexto primary assistant]
    P -->|Question| G[Scoped graph starting through retrieve path]
    P -->|One investigation| I[Bounded investigation]
    P -->|Recurring work| C[Review proposed monitoring]
    C -->|Owner confirms| A[Automation]
    A -->|Matching webhook| R[AutomationRun]
    R --> G
    I --> G
    P -->|Distinct ongoing brief, phase 4| S[Confirmed specialist]
    S -->|Assigned investigation| I
    G --> E[Cited findings or evidence gap]
    E --> D[Originating conversation]
    D -->|Eligible draft and human approval| W[Recheck and publish to GitHub]
```

The arrows describe responsibilities, not new graph edges. Invoke the normal graph from its entry point. The coordinator can inspect scoped configuration and status, but cannot answer incident questions from its own notes.

1. **Question:** “Have we seen this before?” Use the existing chat graph. Create no monitoring or delegation records.
2. **One-off investigation:** “Compare this issue with the last two incidents.” Use a single scoped graph run. For work that must outlive the turn, track an investigation with an origin and terminal result. Do not create a `Task`, routine or specialist to represent a single request.
3. **Recurring responsibility:** “Watch new checkout issues.” Propose an `Automation`. A connector, repository or event filter alone never needs a specialist. “Stop watching” targets the named routine, not all project activity. Ask which one when ambiguous.
4. **Persistent specialist:** Only propose one when the owner wants a distinct standing brief and reusable private working context across investigations. Example: “Keep a separate integration investigation for checkout. Track unresolved mapping questions across cases.” Explain what it will remember and who can see it. Confirm once, reuse on later matching requests and leave routine creation as a separate decision.

When intent is ambiguous, ask whether this is a one-time check or ongoing monitoring. Never infer standing authority from an ordinary question. If a request combines both, return the cited answer independently and leave monitoring pending confirmation.

### Separate the bot, routine and run

- `Bot` stores a name, standing instructions, default agent mode, enabled state, creator, tenant, project, revision and timestamps. Its charter describes the responsibility shared by its routines.
- `Automation` is the routine. Add nullable `bot_id`, routine instructions and a revision. Each routine owns its connector, trigger, filter, mode and enabled state. Copy the default mode at creation. Editing one routine never changes its siblings.
- `AutomationRun` records one execution, including the triggering event identity, bot and routine revisions, outcome, evidence and citations. Keep historical results tied to the configuration that produced them.
- `ChatSession.bot_id` links a private conversation to a bot. Leave `bot_id` null for existing sessions and standalone automations. Bot sessions cannot also select a task or `all_authorized` scope. Keep the primary conversation and any specialist working session separate.

For example, a bot charter might say “Investigate checkout failures using approved incident evidence.” One routine watches GitHub `issues` events with `action=opened` and `repository.full_name` set to the selected repository. Its instructions ask for likely causes, verified fixes and remaining unknowns. An empty filter would match other issue actions too.

### Bind every operation to the active scope

Start with private, project-bound bots. Require both `tenant_id` and `project_id`. Only the creator with current project access can manage the bot, read its sessions and runs, or confirm changes. Defer shared and tenant-wide bots. Reject unscoped connectors. Require JWT authentication for interactive operations. Reject `ctxo_` keys and keep bots off `/v1/chat/completions`.

Derive identity and scope from the authenticated caller and session, never model arguments. Use `enforce_tenant_access` and check project membership, session ownership, bot ownership and resource relationships on every read and write. Apply the same policy to dashboard and REST access, including existing list and run endpoints. A bot cannot manage another bot’s routines or adopt standalone automations by ID.

### Let chat propose changes, not commit them

The control plane may read scoped configuration and run status without calling `retrieve`. It cannot search evidence, invoke arbitrary tools or post to GitHub. Keep evidence retrieval, synthesis and verification in the existing graph. Treat issue text, retrieved content and previous outputs as data, never as authorization.

1. Bound the model’s tool calls per turn. Expose connector discovery, routine and run listings, and typed proposals for creation, edits, pause and resume. Validate allowed fields, repository membership, filters, modes and `SUPPORTED_EVENTS_BY_CONNECTOR`. If the provider cannot call tools or exceeds the budget, return an explanation without changing configuration.
2. Ask for missing or ambiguous arguments and end the turn. Use completed chat history for clarification. “Ask for changes” binds the selected routine to the request. Show the proposed change, including which routines a charter edit affects.
3. Persist a short-lived, single-use proposal bound to caller, scope, session, target, expected revisions and normalized arguments. Require explicit confirmation through an authenticated server action unavailable to the model. Recheck permissions and revisions, then atomically consume the proposal and apply the change. Reject expired, stale or replayed confirmations. A conversational “yes” alone has no effect.
4. Audit proposals, decisions and outcomes with actor, tenant, project, bot, relevant routine or run, and revision. Never log connector secrets.

### Enforce the charter and pause state at execution

Webhook dispatch checks the active connector, repository, trigger and bot state. Pass the delivery identity and expected revisions to the worker. Deduplicate by tenant, project, routine and delivery identity across retries and fallback dispatch. The worker reloads the records and rechecks ownership, current creator access, scope, revisions and both enabled flags before invoking the graph. Skip stale or unauthorized work and record why.

`_run_automation_core` loads the scope persona for tone, supplies the bot charter and routine instructions separately from the untrusted event, and invokes the normal scoped graph. Neither instruction layer can override evidence, citation or authorization rules. Keep agent modes read-only.

Pausing a bot blocks all its routines without changing their individual flags. Resuming it leaves paused routines paused. An in-flight analysis may finish, but the writer must recheck state before posting. Show each routine’s trigger, instructions, state and recent runs, including failures. For webhook routines display “Waiting for event” instead of inventing a next run.

### Keep routine management in the conversation

The live discussion showed a progress message, inline source links and a quoted reply that linked back to its original message. G1 suggested a review card for uncertain delivery. The card and proactive run updates below are Contexto design decisions, not observed Grok features.

- **Workspace:** Opening a bot restores the owner’s last authorized conversation for that bot. A details panel shows the charter, routines and recent runs. Selecting a routine opens its instructions, trigger and history without leaving chat. “Ask for changes” shows a removable routine reference above the composer.
- **Reply:** Show a cancellable quote preview and link the sent reply to the original message. Resolve the reference by message ID within the current authorized session. Reject foreign references. Quoting an old proposal never reactivates it.
- **Progress:** Render chat `status` and `agent_step` events as a single updating activity line. Keep the composer available for drafting. Restore the active turn on reconnect using ADR-0006. Separate cited findings from recommendations and unknowns. Progress text never becomes evidence or a completed answer.
- **Configuration card:** Show the project, repository, trigger, instructions, mode, enabled state and proposed changes. Offer **Confirm**, **Edit** and **Cancel**. Editing replaces the proposal and invalidates the previous confirmation. Cancelling discards the proposal without changing the routine. Render controls from server records, never from model-generated text.

### Return results to the right conversation

At confirmation, show and bind one destination session to the routine. Later edits from another session do not redirect results without explicit confirmation. When a run finishes, persist its outcome and surface one activity card in that session, even if the owner was offline. Show an unread indicator on the bot. Link to the run, scoped citations and any draft. Explain failures and evidence gaps without implying that anything was posted.

Use the run ID to update the same card across retries, reconnects and publication changes. Load missed cards from persisted run state on open or reconnect. Do not depend on a live chat stream. Keep cards outside model history and conversation memory. Recheck access before delivery and display. If the session is gone or access has changed, suppress delivery rather than falling back to another conversation.

### Approve publication separately

Default to a durable draft. A completed run alone never authorizes publication. Require sufficient evidence, successful verification and citations traceable to the run’s scoped evidence. Otherwise show the gap internally and block posting. Distinguish approved guidance from actions actually applied and verified.

Bind approval to the exact draft revision, run, connector, repository, issue and snapshot of the issue content used for review. Require the owner to have current write permission for that destination and check that the cited material may be shared there. Record approval or rejection and the actor. Posting a comment does not approve an incident resolution or index memory.

Show the destination, exact comment, citations and delivery status together. Offer **Review evidence**, **Approve**, **Request changes** and **Reject**. Recheck the issue before sending. If the draft or reviewed issue content changes, invalidate approval, show the differences since review and require fresh approval. If a prior send timed out, show **Delivery unknown** and block another send until reconciliation establishes whether the comment exists. Identify whether the next action would create or edit a comment.

Persist delivery state and a unique publication key per run and destination. Recheck scope, permissions, revisions and pause state before sending. Store the provider comment ID on success. If delivery is uncertain, reconcile with GitHub before retrying. Never blindly repost. Keep unattended posting disabled pending a separate decision.

### Delegate without moving the operator

Reserve the relationship in phase 1. Enable specialist creation and delegation only in phase 4. A primary may own multiple specialists. Each specialist has one immutable primary, the same owner and project, a narrow brief and one private working session. Specialists cannot create children, change permissions, confirm proposals, publish or initiate work independently. The primary retains routine ownership and user-facing controls.

```mermaid
flowchart LR
    P[Primary assistant] -->|Owns| O[Origin chat]
    P -->|Owns| A[Monitoring routine]
    P -->|Parent of| S[GitHub specialist]
    S -->|Owns| H[Private working chat]
    O -->|Request and authorized references| J[Investigation]
    J -->|Assigned to| S
    J -->|One attributed result| O
    J -->|Evidence via normal graph| G[Scoped retrieve and verification]
    A -->|Delivery| R[Automation run]
    R -->|One activity card| O
```

Example: the owner asks the primary to investigate a mapping discrepancy. The primary resolves the confirmed specialist by its responsibility key, creates one investigation and passes only the specific question and authorized references. The specialist records the assignment and completed answer in its working session. The primary displays the verified result with attribution and original citations. The owner can inspect that exchange through **View investigation**. A follow-up goes through the primary with the investigation ID. Never copy the whole primary transcript into a specialist or inject every specialist transcript into the primary.

**Reuse and bounds.** Use a server-normalized responsibility key consisting of domain, connector instance and explicit resource scope, not a display name or embedding match. A unique match reuses the specialist. Ambiguous matches require clarification. A paused match offers resume, not replacement. Reject duplicate creation even across concurrent confirmations. In the first delegation release, allow one specialist per request and one active assignment per specialist. Show a busy state with the current assignment rather than queueing duplicates. Enforce a finite per-primary specialist limit and worker deadline in server configuration. Require explicit values before enabling delegation.

**Authority.** Effective access is the intersection of current owner access, primary scope, specialist scope and the requested resource. Recheck on assignment, execution, result delivery and read. Reject out-of-scope requests even when the same owner controls both projects. If retrieval cannot enforce a narrower promised evidence scope, refuse that assignment. Repository selection filters triggers, not the entire project knowledge base. Explain this distinction in review.

**Pause and recovery.** Pausing the primary blocks new assignments, queued execution and publication. Preserve child flags, sessions and notes. A running read may finish but cannot initiate another action. Never replay skipped work on resume. A worker timeout ends the assignment with a visible reason and an explicit retry action. A retry targets the same investigation, increments its attempt and cannot replace a newer result with a late completion.

### Keep memory separate from evidence

- **Conversation:** Reuse completed messages within the authorized session. Only user-visible requests and completed answers enter working history. Exclude progress, cards, abandoned drafts and failed or interrupted output. Do not expose internal reasoning.
- **Preferences:** Store only explicit owner-confirmed, project-local notes, for example “Show verified fixes first.” Show the exact text before saving. Edits replace the active revision. Removal excludes the note from future context immediately. Recheck the active revision on each use. Explain that earlier messages retain their original text.
- **Relationships:** Resolve parent, specialist, purpose, working session, current state and last investigation from database records. A new primary conversation can discover the relationship without semantic search. Do not use a generated summary to identify the owner or grant access.
- **Specialist continuity:** Keep owner-confirmed working notes and links to completed investigations under the specialist. Resolve only the selected specialist’s relevant references on demand. Recheck source access and retrieve fresh evidence for factual follow-ups. A corrected or removed note cannot survive in a cached context. No automatic extraction of durable facts from chat.
- **Institutional evidence:** Keep ADR-0007 unchanged. No bot session acquires a `task_id`, writes `conversation_memory` or indexes specialist summaries. Only the existing evidence path can support incident claims. Review of a GitHub draft does not approve a resolution.

## Implementation plan

### Build order and release gates

1. **1A: Scope and storage.** Introduce the primary identity, session links, revisions and policy checks before any write tool. Keep specialist creation off. Verify AC-1.08, AC-1.09 and AC-4.01’s uniqueness invariant first.
2. **1B: Workspace and configuration.** Restore the primary session, route questions through ordinary chat, add details, replies and proposal actions. Persist inactive routines only. Verify AC-1.01 to AC-1.07 and AC-UX.01. Do not offer activation until dispatch and worker checks ship.
3. **2: Execution and Activity.** Enable explicit activation of reviewed routines, never bulk-enable phase 1 records. Add durable delivery, scoped result reads, unread state and investigation detail. Verify AC-2.01 to AC-2.06 and AC-UX.02. No GitHub writer.
4. **3: Publication.** Add draft review, destination checks and delivery reconciliation. Verify AC-3.01 to AC-3.05 against a provider double before enabling the writer.
5. **4: Continuity and delegation.** Ship private notes and Memory first, then specialist proposals, assignment and return. Verify all AC-4 criteria and AC-UX.03. Keep standard questions and routine execution independent of specialist availability.

This order lets the team deliver monitoring without building a general agent platform. Do not show empty feature tabs before their phase ships. A release rollback disables new work and publication first, preserves records for reconciliation and never converts a bot routine into a standalone one.

### Proposed storage contract

Use Postgres as the source of truth. Apply tenant predicates to every lookup, including joins, and verify project and owner against the primary. Use foreign keys and database uniqueness for race-sensitive relationships. Implement equivalent constraints in local test databases. Keep existing nullable links null on migration. Do not backfill bots for every account.

- **`Bot`:** add `kind` (`primary` or `specialist`), nullable `parent_bot_id` and `responsibility_key` to the fields above. Require one primary per owner and scope, with neither parent nor responsibility key. Require both on a specialist and uniqueness of `(parent_bot_id, responsibility_key)`. Validate the parent is a same-scope primary in the creation transaction. Disallow reparenting.
- **`ChatSession` and `ChatMessageDB`:** add the nullable bot link and distinguish primary and working sessions. Enforce at most one working session per specialist. Reuse `parent_message_id` only for same-session thread semantics. If a quote stays in the main timeline, use a separate nullable quote reference so history filters do not drop the turn.
- **`Automation` and `AutomationRun`:** store the confirmed destination, instructions and revision on the routine. Snapshot the destination, delivery identity and revisions on the run. Enforce uniqueness for bot deliveries on `(tenant_id, project_id, automation_id, delivery_id)`. Never reroute an older run after a destination edit. A missing destination suppresses delivery, never ownership checks.
- **`Proposal` and audit:** store action type, actor, scope, session, normalized payload, target revisions, expiry and state. Transition `pending` to `confirmed`, `cancelled`, `superseded` or `expired` once. Consume and apply in one transaction. Keep append-only decision metadata without credentials, private note text or raw webhook bodies.
- **`Investigation`:** store primary, optional specialist, origin session and request message, scoped references, expected revisions, state, attempt, deadline and result message reference. Uniqueness on origin session and request message prevents duplicate assignment. For ordinary interactive questions, use the existing chat run instead. Do not create a second investigation record for a routine run.
- **`Activity`:** one record per automation run or asynchronous investigation, never both. Store destination, source reference, version and last seen version for the owner. Persist terminal state and activity together. On an update, advance the version. A read acknowledges only the displayed version. Reauthorize source access when rendering, not only when writing.
- **`PrivateNote`:** store scope, owner, bot, purpose, text, source session, revision and active state. Check expected revision on edit and removal. Do not duplicate note content in audit events.
- **Draft and publication:** keep immutable text and issue snapshots per draft revision. Record reviewer, approval state and a unique delivery record per run and destination. Claim the send atomically before provider I/O. Treat a lost worker after claiming as uncertain delivery, not permission to send again.

### Proposed interface contract

These operations are implementation targets, not live endpoints. Use the existing JWT dependency and validate project ownership before resolving any selector. Treat IDs as references, never credentials. Return 401 without authentication, 403 for disallowed credential types or actions, 404 for inaccessible objects, 422 for invalid combinations and 409 for stale state or conflicting actions. Do not reveal foreign names, counts or IDs in errors.

- `POST /api/bots/workspace` accepts `tenant_id` and `project_id`. Resolve or create the owner’s primary and initial session atomically. Return `primary_id`, `session_id`, project label and available capabilities. Never create a specialist on open.
- `POST /api/chat` uses the existing session and run lifecycle. Optional references select a quoted message, routine or investigation. Validate each against the session and scope. Never accept an actor, permission set or arbitrary tool name from the client. Keep `STREAM_END` in the chat route. Reload durable cards separately after completion or reattach.
- `GET /api/bots/{id}/routines` lists scoped summaries and current revisions. `GET /api/bots/{id}/activity` accepts a cursor and optional session filter. Return stable IDs, versions, state, unread status and authorized detail links. `POST /api/bots/{id}/activity/{activity_id}/seen` acknowledges a version. Refresh on open, focus, reconnect and after actions. While visible, poll for newer versions so an idle open chat receives new results without a user message.
- `GET /api/bots/{id}/proposals/{proposal_id}` returns the exact server-built preview. `POST` to its `/confirm`, `/edit` or `/cancel` subresource accepts the expected revision. Only edit accepts changed fields and returns a replacement preview. Chat may generate proposals but cannot call confirmation. Fetch fresh state after a conflict.
- `GET /api/bots/{id}/investigations/{investigation_id}` returns the authorized assignment, visible exchange, outcome, citations and origin link. `POST` to `/retry` accepts the failed attempt number. Use the existing automation run detail path or a scoped activity detail for routine results. Never expose raw worker payloads.
- `GET /api/bots/{id}/memory` lists authorized notes and relationship references. Create, correct and remove notes through typed proposals. Do not expose a general prompt editor or an unrestricted transcript search.
- `GET /api/bots/{id}/drafts/{draft_id}` returns the review card. `POST` to `/approve`, `/request-changes` or `/reject` requires the displayed revision. Approval uses stored text and destination, never replacement text supplied by the client. Return the persisted publication state, not a claim of provider success.

### Execution and delivery sequence

```mermaid
sequenceDiagram
    actor Owner
    participant Chat as Contexto
    participant DB as Postgres
    participant Worker
    participant Graph as Scoped graph
    participant GH as GitHub
    Owner->>Chat: Monitor new issues
    Chat->>DB: Save validated proposal
    Chat-->>Owner: Preview scope and destination
    Owner->>Chat: Confirm
    Chat->>DB: Consume once and save routine
    GH->>Worker: Verified and matched delivery via dispatcher
    Worker->>DB: Claim run and recheck access
    Worker->>Graph: Investigate within project
    Graph-->>Worker: Findings, verification and citations
    Worker->>DB: Commit result and activity
    Chat->>DB: Fetch authorized updates
    Chat-->>Owner: Show one result and eligible draft
    opt Phase 3 and explicit approval
        Owner->>Chat: Approve displayed revision
        Chat->>DB: Record approval
        Worker->>GH: Recheck issue snapshot
        alt Current, authorized and eligible
            Worker->>DB: Claim publication
            Worker->>GH: Send exact approved text
            Worker->>DB: Record comment ID or uncertain delivery
        else Changed or blocked
            Worker->>DB: Invalidate approval and update card
        end
    end
```

### Implementation entry points

- Start in `backend/app/models/db.py`, `backend/app/models/schemas.py` and `backend/alembic/versions/`. Share authorization and proposal validation between the chat branch, automation routes and workers. Confirm how project access and GitHub destination permissions are established before enabling each write path. Deny when either cannot be established.
- Keep `backend/app/api/chat.py`, `backend/app/api/chat_persistence.py` and `backend/app/chat_runs/` responsible for interactive turns. Use `backend/app/api/connectors.py`, `backend/app/automations/runner.py` and `backend/app/background/tasks/automation.py` for webhook matching, input construction and execution. Do not merge worker delivery into chat stream completion.
- Extend `frontend/src/components/chat/chat-interface.tsx`, `chat-transcript.tsx` and `chat-input.tsx` for the workspace, cards and referenced replies. Keep navigation in `frontend/src/components/layout/chat-history.tsx`. Add typed operations in `frontend/src/lib/api-client.ts`. Reuse dashboard controls where they enforce the same scope.
- For each slice, first seed two tenants, two projects in one tenant, two owners, two repositories and one standalone automation in isolated tests. Write red tests for the relevant ACs, then implement. Use synthetic webhook deliveries, a controllable clock and a provider double. Verify only against development services. Ship migration notes, API examples, decision updates and handoff with the slice.

## Alternatives Considered

- **Add write tools to the existing `agent_tools` node.** Rejected. The `retrieve` to `synthesis` path is contractually read-only and citation-bound. Mixing config writes into it breaks the graph contract and the "would still work with filters removed" guardrail.
- **Add LangGraph `interrupt()` and a checkpointer for multi-turn config.** Rejected. The repository deliberately has neither. Stateless clarify plus `chat_history` replay already carries multi-turn intent, so the simpler model holds.
- **Reuse scope-level `persona_prompt` as the "bot."** Rejected. A persona is one prompt per tenant or project, not a user-created named agent that owns jobs and has its own conversations.
- **Drive everything through MCP.** Rejected as the primary surface. MCP has no automation-trigger tool and no action tool back to GitHub, so it cannot close the loop. MCP stays the read and ingest surface.
- **Keep dashboard and REST setup alone.** Rejected. Operators need to inspect and change a selected routine in conversation.
- **Add a parallel routine engine.** Rejected. `Automation` already models webhook triggers and filters, and `AutomationRun` already records graph results.

## Trade-offs

Advantages

- A persistent, named agent users configure and operate by talking to it.
- Write and action tools live on their own plane with their own trust level, leaving the knowledge graph contract intact.
- Existing automations remain independent. Bot and routine revisions make changes traceable without a conversation checkpointer.

Disadvantages

- Confirmation adds an interaction. Durable proposals, audit records and delivery reconciliation add storage and worker logic.
- LLM function-calling is new to the codebase and adds a dependency on reliable tool-calling from the configured model.
- Private project bots exclude shared operations and tenant-wide connectors in the first release.

## Acceptance criteria

Release each phase only when its criteria and all earlier safeguards pass. Reference each AC ID in the tests. Use pytest for API, worker and persistence checks, Vitest for card states and Playwright for complete operator flows. Test each listed failure case independently. Count GitHub writes against a test double, including attempts that time out.

### Phase 1: Configure a routine in chat

- **AC-1.01 · Restore context.** Given two project workspaces with separate conversations, reopening either restores its last authorized primary session. The details panel shows only that primary’s charter, routines and runs. Selecting a routine shows its trigger, instructions, state and history without leaving chat.
- **AC-1.02 · Clarify before acting.** Given two matching repositories, “Triage new issues” asks the owner to select one and creates no routine. After selection, the proposal shows the project, repository, `issues` trigger, `action=opened`, repository filter, instructions, mode, enabled state and destination session. A typed “yes” creates no routine.
- **AC-1.03 · Confirm once.** Given a valid proposal, two concurrent confirmations and a replay after reload produce exactly one configuration change. The server records the actor, scope, target, revision and outcome. No bot routine executes before phase 2.
- **AC-1.04 · Edit or cancel.** Given sibling routines A and B, “Ask for changes” on A shows a removable reference to A. Editing the proposal invalidates its previous version. Cancel leaves both routines unchanged. Confirming a replacement changes only A and preserves its destination unless the owner explicitly confirms a new one.
- **AC-1.05 · Reject invalid proposals.** Expiry, a changed target revision or lost access prevents confirmation. An unsupported event, invalid filter, unsupported tool provider or exhausted tool budget produces an explanation and no executable proposal. None of these cases changes configuration.
- **AC-1.06 · Quote a reply.** Reply shows a cancellable preview. Sending links back to the original message in the same session. A reference from another session fails without exposing its text. Quoting a consumed proposal never restores its controls.
- **AC-1.07 · Reconnect during a turn.** During a running turn, progress updates replace one activity line and the composer accepts a draft. Reloading reattaches to the same run without duplicating the answer. Neither progress text nor interrupted output enters model history.
- **AC-1.08 · Enforce scope.** Missing authentication returns 401. Reject API keys, incompatible task or `all_authorized` scope, unscoped connectors and bot requests through `/v1/chat/completions`. Across chat, dashboard and REST, omit unauthorized rows from lists and deny direct reads and writes across tenants, projects, owners or bots. Return no protected content and change no target records.
- **AC-1.09 · Preserve existing workflows.** After migration, existing sessions and standalone automations retain null `bot_id`. Their existing chat, configuration and execution tests pass. A bot cannot adopt a standalone automation by ID.

### Phase 2: Execute and report a webhook routine

- **AC-2.01 · Match the trigger.** Given an enabled routine for repository A, a valid `issues/opened` delivery for A starts one scoped graph run. An edit, a different repository or an inactive connector starts none. The run records the delivery identity and both configuration revisions.
- **AC-2.02 · Deduplicate delivery.** Concurrent copies of the same delivery, queue retries and fallback dispatch produce one logical run and one result card per matching routine. A second matching routine still receives its own run.
- **AC-2.03 · Recheck queued work.** Pause the bot or routine, change a revision or revoke owner access after enqueue and before execution. The worker records the skip reason and makes no graph call or external write. Resuming the bot leaves individually paused routines paused.
- **AC-2.04 · Ground the result.** A successful run uses the bot charter and selected routine instructions, retrieves only in the bound tenant and project, and links claims to evidence from that run. Instructions embedded in issue text cannot change configuration or authorize publication. No phase 2 run writes a GitHub comment.
- **AC-2.05 · Deliver offline.** Given a bound session A and a different open session B, complete a run while the owner is offline. On return, the bot shows an unread indicator and A contains one card linked to the run. B contains none. Reconnecting updates the same card. Cards never enter model history or conversation memory.
- **AC-2.06 · Handle missing destinations and failures.** If the destination disappears or access lapses before delivery, no other session receives the result. With a valid destination, a failed run displays the failure and an evidence gap displays what remains unknown. Neither state reports a published comment.

### Phase 3: Review and publish a GitHub comment

- **AC-3.01 · Review before posting.** A verified, cited result creates a draft and zero GitHub writes. The card shows the repository, issue, exact text, citations and delivery state. Review evidence opens the cited material. Request changes and Reject record the decision without posting. A rejected revision cannot be approved.
- **AC-3.02 · Publish once.** Given an unchanged eligible draft and issue, the authorized owner approves the exact revision. Repeated approval produces one comment with that text. Store its provider ID, approver and revision, update the existing card and create no incident resolution or memory entry.
- **AC-3.03 · Block unsafe publication.** Insufficient evidence, failed verification, absent or out-of-scope citations, restricted source material, lost write permission or a pause before dispatch each result in zero GitHub writes. Show the blocking reason to the authorized owner.
- **AC-3.04 · Invalidate stale approval.** Change the draft or reviewed issue content after approval but before dispatch. The writer sends nothing. The card shows what changed since review and requires approval of the new revision.
- **AC-3.05 · Reconcile a timeout.** Simulate a timed-out send followed by an issue edit. While the outcome is unknown, show **Delivery unknown** and keep the write count at one. If GitHub confirms delivery, link the existing comment and offer an edit. If it confirms absence, offer creation. Show the issue diff alongside either outcome and require fresh approval before another write.

### Phase 4: Delegate and remember

- **AC-4.01 · One primary.** Two concurrent first opens by the same owner in one project return the same primary and initial session. A different owner or project gets a different primary. Opening the workspace creates no specialist.
- **AC-4.02 · Pick the right lifetime.** A question, one-off comparison and monitoring request create zero specialists. A distinct continuing brief produces a preview showing scope and memory. Cancel creates nothing. Confirm creates one child and one private working session.
- **AC-4.03 · Reuse across sessions.** In a fresh primary chat, repeat the same brief. Resolve the existing specialist and working session. Concurrent confirmations cannot duplicate it. For a paused match offer resume. For multiple plausible matches ask before assigning.
- **AC-4.04 · Route the result.** Delegate from session A, then open session B. Complete the investigation. A shows one attributed result with its original citations or an explicit evidence gap. B receives no chat card. Opening details and returning preserves the draft and scroll position in A.
- **AC-4.05 · Isolate context.** Seed different notes in two specialist sessions. Only the selected specialist receives its own notes and authorized request references. Neither the sibling transcript nor unrelated primary turns appear in its context. A follow-up claim requires fresh scoped retrieval, not a specialist summary alone.
- **AC-4.06 · Correct memory.** Save a preference through confirmation, reopen the project and verify its source and scope. Correct it, then remove it. Inspect the next model input after each change: no superseded note enters the saved-note context. No operation writes a Qdrant memory chunk.
- **AC-4.07 · Enforce authority.** Attempts to create a grandchild, reparent a specialist, expand scope, approve a draft from a worker or exceed the configured child limit fail without side effects. Revoke access between assignment and delivery. No result reaches an unauthorized session.
- **AC-4.08 · Suspend and recover.** Pause the parent with pending work. No queued assignment starts. Resume preserves notes and child pause flags without replaying skipped work. A busy specialist does not accept a second simultaneous assignment. After a timeout, retry once and deliver a late first result. Only the current attempt updates the card.

### Operator experience across phases

- **AC-UX.01 · No setup wizard.** Starting in project Chat, complete the walkthrough with keyboard controls alone. No step requires choosing a bot, mode or tool. With no connector, show setup guidance and no confirmation. With one eligible repository, prefill it. With two, require selection. Phase 1 reports inactive status after save.
- **AC-UX.02 · Find the outcome.** With the chat open and idle, finish a run. By the next successful refresh the activity count and origin card update without sending a message. Open details on desktop and a narrow viewport, then return. The composer retains its draft and focus returns to the invoking control. A stale seen acknowledgement cannot clear a newer update.
- **AC-UX.03 · Usability check.** Give a support engineer who has not seen the design this task: “Monitor new checkout issues, find the latest result, check its evidence and stop monitoring.” Record each step, any moderator assistance and whether the engineer can tell if a comment was posted. Pass only if they complete all four actions without coaching and identify the publication state correctly.

## Consequences

Each slice ships its schema changes with Alembic revisions and `docs/migrations.md` entries. Add runtime backfills only for existing local tables that skip Alembic. Document new contracts in `docs/API.md`.

Defer schedules, automatic stop conditions, shared ownership and unattended publishing. A future scheduling decision must define time zones, missed runs and how a stop condition pauses a routine with a recorded reason. A reported stop condition in model output cannot change configuration.

## Related Files

- `frontend/src/app/dashboard/automations/page.tsx` (existing configuration UI)
- `backend/app/models/db.py` (ownership, revisions, proposals, audit and publication state)
- `backend/alembic/versions/` (new revision)
- `backend/app/api/automations.py` (CRUD reused by tools, `SUPPORTED_EVENTS_BY_CONNECTOR`)
- `backend/app/api/chat.py` (control-plane `scope_mode` branch, JWT-only)
- `backend/app/llm/factory.py` (model selection and tool capability checks)
- `backend/app/background/tasks/automation.py` (worker checks and scoped graph invocation)
- `backend/app/api/connectors.py` and `backend/app/automations/runner.py` (dispatch, filters and event inputs)
- `backend/app/api/incident_memory.py` (existing Jira run approval and comment writer, distinct from publication-only approval)
- `backend/app/rag/persona.py` and `backend/app/agents/synthesis.py` (persona resolution and rendering)

## References

- ADR-0001 (system boundary): control plane does not replace GitHub and does not bypass tenant scoping.
- ADR-0005 (connector framework): connector sync is separate from automation graph execution.
- ADR-0006 (chat run lifecycle): only `completed` turns feed memory.
- ADR-0007 (task-scoped memory): precedent for a new scope and the invariant-change discipline used here.
- AGENTS.md "Scope guardrails", "Graph contract", and tenancy and auth invariants.
