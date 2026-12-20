# ADR-0008: Conversational automation bots (control plane)

Status

Proposed

Date

2026-12-19

## Context

Automations exist today but are configured only through REST CRUD. A `GitHub` `issues` webhook arrives at `POST /api/webhooks/github` (`backend/app/api/connectors.py`), matches `Automation` rows, and runs the agent graph headless in `_run_automation_core` (`backend/app/background/tasks/automation.py`). An operator sets up each `Automation` by hand: pick a connector instance, an `event_type`, an `event_filter`, and an `agent_mode`. There is no way to say, in chat, "whenever a new GitHub issue is created, review it and add root cause and fixes," and have the system set that up.

Users asked for the Grok "bots" pattern: a persistent, named agent you create and then talk to. You give it a standing charter in natural language, it asks for whatever it still needs, it sets up the work, and later you ask it for status, change its behavior, or stop it.

Contexto has no entity for this. The nearest thing is `persona_prompt`, a single system prompt attached to a tenant or project (`backend/app/models/db.py`, `load_persona_for_scope`). That is scope-level tone, not a user-created named agent that owns jobs and conversations.

Three facts about the current chat graph shape this decision:

- The `agent_tools` node is hardcoded and read-only (`search_knowledge`, `get_document_chunks` in `backend/app/agents/agent_tools.py`). There is no LLM function-calling, no tool registry, and no write or action tool anywhere in the graph.
- Clarification is stateless. A node sets `needs_clarification`, routes to `clarify`, and the turn ends. There is no LangGraph `interrupt()`, no checkpointer, and no `thread_id`. The next turn resumes from `chat_history` keyed by `session_id`.
- All nine agent modes are read-only post-synthesis processors (`backend/app/agents/modes.py`). None take actions.

## Problem

Letting a user configure and operate automations by chatting needs write and action tools (create, update, disable an `Automation`; read `AutomationRun` status; resolve a connector instance). The AGENTS.md graph contract keeps the `retrieve` to `synthesis` path read-only and citation-bound, and requires an ADR for any tool loop or action path that bypasses `retrieve` or tenant scoping. Adding write tools into that path would break the contract and risk cross-tenant config writes. The feature needs its own boundary, its own trust level, and its own persistent entity.

## Decision

1. **A `Bot` is a first-class control-plane entity, separate from the knowledge graph.** New `Bot` model (`tenant_id` NOT NULL, `project_id` nullable, `name`, `instructions`, `default_agent_mode`, `enabled`, `created_by_user_id`, timestamps). A bot is a durable, named, tenant and project scoped agent that owns the automations it creates and the conversations held with it.

2. **Two planes, cleanly separated.** The knowledge plane (the existing `retrieve` to `synthesis` to modes graph) stays read-only and citation-first and is not touched. The control plane is the bot: a conversational agent that manages configuration and actions. Knowledge still reaches the bot's jobs only through the existing graph, because a bot's automation runs `_run_automation_core`, which invokes the normal tenant-scoped graph. No knowledge retrieval bypasses `retrieve`.

3. **Control-plane tool loop with LLM function-calling.** The bot runs a bounded tool-calling loop using `llm.bind_tools(...)` on the LangChain chat model returned by `backend/app/llm/factory.py`. Call depth is capped the same way as `rag_max_tool_calls` (`backend/app/config.py`). This is new; the knowledge graph keeps its hardcoded read-only tools.

4. **The tool surface wraps existing CRUD, tenant-scoped on every call.**
   - `list_connector_instances()` resolves "my repo" to a `connector_instance_id`.
   - `list_automations(bot_id)` and `list_automation_runs(bot_id, automation_id?, limit)` report configuration and status.
   - `create_automation(bot_id, connector_instance_id, event_type, event_filter, agent_mode, name)`.
   - `update_automation(automation_id, **changes)` for enhancements.
   - `set_automation_enabled(automation_id, enabled)` for stop and resume.
   Every tool takes the caller's identity, enforces `enforce_tenant_access`, and refuses a `connector_instance_id` or `automation_id` outside the caller's `tenant_ids`. `event_type` is validated against `SUPPORTED_EVENTS_BY_CONNECTOR` (`backend/app/api/automations.py`).

5. **Ownership by foreign key, nothing else new in the automation path.** `Automation` gains a nullable `bot_id`; `ChatSession` gains a nullable `bot_id`. `Automation`, `AutomationRun`, the webhook dispatch, the Celery runner, and the agent modes are unchanged. A bot is mostly an owner, a persona, and a conversation root over machinery that already exists.

6. **Clarification stays stateless; no checkpointer is added.** When the bot lacks a required argument it asks the user and ends the turn, exactly like the current `clarify` path. The next turn reconstructs intent from `chat_history`. An optional structured `pending_intent` on `ChatSession` may be added later for robustness, but is out of scope here.

7. **Persona reuse.** A bot's `instructions` are injected as the system persona through the existing `build_persona_section` path in `backend/app/agents/synthesis.py`, the same mechanism as tenant and project `persona_prompt`.

8. **Write-back to a source of record defaults to draft-for-approval.** When a bot's automation posts back to GitHub (a new comment writer mirroring `_write_jira_comment` in `backend/app/api/incident_memory.py`), the default is to produce a draft that a human approves before it posts. Auto-post with no human in the loop is opt-in per automation, recorded on the automation, and audited. This keeps the AGENTS.md grounded-guidance posture.

9. **Bots are JWT-only.** The control plane rejects `ctxo_` API keys and stays off `/v1/chat/completions`, matching the posture of generic `all_authorized` chat. Every bot action is logged with `tenant_id` and `user_id`.

## Alternatives Considered

- **Add write tools to the existing `agent_tools` node.** Rejected. The `retrieve` to `synthesis` path is contractually read-only and citation-bound. Mixing config writes into it breaks the graph contract and the "would still work with filters removed" guardrail.
- **Add LangGraph `interrupt()` and a checkpointer for multi-turn config.** Rejected. The repository deliberately has neither. Stateless clarify plus `chat_history` replay already carries multi-turn intent, so the simpler model holds.
- **Reuse scope-level `persona_prompt` as the "bot."** Rejected. A persona is one prompt per tenant or project, not a user-created named agent that owns jobs and has its own conversations.
- **Drive everything through MCP.** Rejected as the primary surface. MCP has no automation-trigger tool and no action tool back to GitHub, so it cannot close the loop. MCP stays the read and ingest surface.
- **Keep REST-only automation setup.** Rejected. It does not meet the stated need: conversational setup, status, enhancement, and stop against a persistent named agent.

## Trade-offs

Advantages

- A persistent, named agent users configure and operate by talking to it.
- Write and action tools live on their own plane with their own trust level, leaving the knowledge graph contract intact.
- Almost entirely an owner and persona layer over existing automations, runs, webhook dispatch, and modes.
- No new state infrastructure; stateless clarify and `chat_history` resume are reused.

Disadvantages

- Introduces the first action and write tool loop in the product. Tenant isolation on every tool becomes the headline security surface.
- LLM function-calling is new to the codebase and adds a dependency on reliable tool-calling from the configured model.
- Auto-post, if enabled, writes to a system of record from an agent loop; it is gated behind explicit opt-in and audit, and its default stays draft-for-approval.

## Consequences

- A schema change ships with a new Alembic revision and a `docs/migrations.md` entry, plus `_ensure_*` backfills in `init_db()` for local databases that skip Alembic (`Bot` table, `Automation.bot_id`, `ChatSession.bot_id`).
- A new tenant and bot wide `AutomationRun` listing is needed; today only per-automation `GET /api/automations/{id}/runs` exists.
- Any future change that lets a bot act outside tenant or project scope, or that defaults auto-post on, must update this ADR.
- The GitHub comment writer and the draft-or-approval write-back are a dependency of a useful bot and ship with the feature.

## Related Files

- `backend/app/models/db.py` (`Bot`, `Automation.bot_id`, `ChatSession.bot_id`, `_ensure_*`)
- `backend/alembic/versions/` (new revision)
- `backend/app/api/automations.py` (CRUD reused by tools, `SUPPORTED_EVENTS_BY_CONNECTOR`)
- `backend/app/api/chat.py` (control-plane `scope_mode` branch, JWT-only)
- `backend/app/llm/factory.py` (`bind_tools` on the chat model)
- `backend/app/background/tasks/automation.py` (`_run_automation_core`, unchanged)
- `backend/app/api/connectors.py` (`POST /api/webhooks/github`, dispatch, unchanged)
- `backend/app/api/incident_memory.py` (`_write_jira_comment` pattern for the new GitHub writer)
- `backend/app/agents/synthesis.py` (`build_persona_section` for bot instructions)

## References

- ADR-0001 (system boundary): control plane does not replace GitHub and does not bypass tenant scoping.
- ADR-0005 (connector framework): automations run through the existing framework.
- ADR-0006 (chat run lifecycle): only `completed` turns feed memory.
- ADR-0007 (task-scoped memory): precedent for a new scope and the invariant-change discipline used here.
- AGENTS.md "Scope guardrails", "Graph contract", and tenancy and auth invariants.
