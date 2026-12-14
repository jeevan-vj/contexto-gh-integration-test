# Agent Modes

Contexto now uses a single request field, `agent_mode`, to drive bounded mode-specific behavior on top of the shared RAG graph.

## Request contract

- Preferred: `agent_mode` on `POST /api/chat`
- Backward-compatible: `research_mode=true` still maps to `agent_mode=research` when `agent_mode` is not set
- Per-message tool: `web_search=true` requests one Tavily pass after the first KB retrieve/tool/rerank/grade pass
- Supported modes:
  - `pipeline` (default)
  - `research`
  - `triage`
  - `root_cause`
  - `fix_plan`
  - `knowledge_gap`
  - `policy_compliance`
  - `incident_commander`
  - `onboarding_tutor`

## Shared graph shape

```
gatekeeper → [triage?] → planner → retrieve → agent_tools → rerank → grade → [web_search?] → synthesis → verify
                                                                               └─needs_retry→ retrieve
verify → mode_router → mode node/passthrough → END
```

Safety invariants remain unchanged:

- bounded retrieve and verify retries
- tenant/project-scoped retrieval
- Tavily search is single-pass, preserves KB evidence, and is excluded from strict policy mode
- synthesis remains the final answer generator

## Scoped comparisons (2026-12-14)

`grade_evidence.py` checks explicit comparisons to another customer, account, client, workspace or tenant. For example, an engineer can ask whether another client's symptoms match a local incident. Retrieval stays within the selected scope.

With candidate evidence, the grader makes one model call even if general grading is off. It requires an affirmative decision, a matching excerpt ID and a phrase of at least two words in both the question and that excerpt. It examines up to six excerpts. Missing support, invalid output and provider errors lead to insufficient evidence. No comparison retry or external search follows.

This conservative check can miss paraphrases. It checks relevance, not access. Requests with attachments, explicit web search or `all_authorized` keep their existing paths.

## Mode behavior summary

| Mode | Primary behavior | Acceptance output |
|------|------------------|-------------------|
| `pipeline` | Standard grounded Q&A | Normal answer + citations |
| `research` | Enables deeper planner/tools/grade/verify behavior | Enhanced evidence loop |
| `triage` | Retrieve for explicit historical incident lookups that meet the minimum word count. Ask for missing diagnostic details on other incomplete requests. | Cited answer, insufficient evidence or targeted follow-ups |
| `root_cause` | Hypothesis generation with supporting context | `root_causes[]` |
| `fix_plan` | Actionable remediation plan | `fix_steps`, `risk_level`, `rollback_plan`, `test_plan` |
| `knowledge_gap` | Missing-knowledge backlog from weak grounding | `missing_topics`, `candidate_sources`, `ingestion_tasks` |
| `policy_compliance` | Policy-filtered strict answers only | `policy_verdict`, `exception_required` |
| `incident_commander` | Incident timeline and command plan | `incident_timeline`, `top_hypotheses`, `next_30_min_plan`, `status_update_draft` |
| `onboarding_tutor` | Guided teaching flow from KB evidence | `lesson_plan`, `quiz_questions`, `recommended_docs` |

## SSE contract

Existing event types are unchanged; payloads now include mode metadata:

- `agent_step`: includes `mode` and `step_kind`
- `done`: includes the final `answer`, `agent_mode`, optional `mode_summary`, and additive
  `web_search_used`, `web_search_result_count`, and `web_search_degraded` fields

Backward compatibility:

- older clients can ignore these new fields
- `research_mode` request flag still works

## Configuration knobs

| Setting | Default | Purpose |
|---------|---------|---------|
| `agent_default_mode` | `pipeline` | Global fallback mode |
| `policy_mode_strict` | `true` | Enforce strict policy-only fallback behavior |
| `triage_min_question_words` | `8` | Threshold for triage clarification |
| `rag_grade_evidence_enabled` | `false` | Global grade node enable |
| `rag_llm_grade_enabled` | `false` | LLM evidence grading |
| `rag_max_retrieve_passes` | `2` | Bounded retrieve loop |
| `rag_web_search_enabled` | `false` | Allow one Tavily pass for automatic weak-evidence fallback or an explicit per-message request |
| `tavily_api_key` | empty | Tavily credential; required before automatic or explicit search can route |
| `rag_web_search_max_results` | `3` | Maximum normalized HTTPS results |
| `rag_web_search_timeout_seconds` | `5` | Provider request timeout |
| `rag_verify_enabled` | `false` | Global verify node enable |
| `rag_verify_faithfulness_threshold` | `0.6` | Verification pass threshold |
| `rag_max_verify_passes` | `1` | Bounded verify loop |

## Observability

- `done.agent_mode`, `done.mode_summary`, `done.verification`
- `agent_step.mode`, `agent_step.step_kind`
- persisted in `agent_trace_json` for session history replay

## Tavily fallback boundary

As of 2026-08-06, automatic web search still runs only when grading is active,
KB evidence is weak after `rag_max_retrieve_passes`, Tavily is
enabled/configured, and strict policy mode is not active. An explicit
`web_search=true` request instead runs once after the first KB
retrieve/tool/rerank/grade pass, even when KB evidence is strong or grading is
disabled. Normalized web chunks are appended to KB chunks before synthesis.

Explicit requests are rejected before streaming with `503` when Tavily is not
enabled/configured and `422` in strict policy mode. Provider failures during an
explicit request fail the graph and surface through the existing SSE error
path; automatic fallback failures still continue to KB-only synthesis.

The outbound request uses only the rewritten query (or current message), after
PII redaction; chat history is never sent. Only Tavily snippets with HTTPS URLs
are normalized into `web_search` evidence, and returned pages are not fetched.

The composer exposes this as a local, removable Web search chip. Selection is
captured into one request and reset immediately after the send attempt captures
the payload. The same behavior applies in the main and thread composers.

## Implementation note: 2026-08-06

- Impacted components: `ChatRequest`, `AgentState`, grade routing, chat request
  validation, `useChatStream`, and both composers that reuse `ChatInput`.
- Decision: explicit search combines the first tenant-scoped KB pass with one
  normalized Tavily pass regardless of evidence strength or global grading.
- Failure behavior: missing server configuration and strict policy are rejected
  before SSE streaming; explicit provider failures do not silently produce a
  KB-only answer.
- Invariant: automatic weak-evidence fallback behavior remains unchanged and
  synthesis still owns every final answer.
