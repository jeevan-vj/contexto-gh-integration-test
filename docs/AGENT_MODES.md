# Agent Modes

Contexto now uses a single request field, `agent_mode`, to drive bounded mode-specific behavior on top of the shared RAG graph.

## Request contract

- Preferred: `agent_mode` on `POST /api/chat`
- Backward-compatible: `research_mode=true` still maps to `agent_mode=research` when `agent_mode` is not set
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
gatekeeper → [triage?] → planner → retrieve → agent_tools → rerank → grade → synthesis → verify
                                                                               └─needs_retry→ retrieve
verify → mode_router → mode node/passthrough → END
```

Safety invariants remain unchanged:

- bounded retrieve and verify retries
- tenant/project-scoped retrieval
- synthesis remains the final answer generator

## Mode behavior summary

| Mode | Primary behavior | Acceptance output |
|------|------------------|-------------------|
| `pipeline` | Standard grounded Q&A | Normal answer + citations |
| `research` | Enables deeper planner/tools/grade/verify behavior | Enhanced evidence loop |
| `triage` | Structured clarifying questions before deep retrieval | 3-5 targeted follow-ups |
| `root_cause` | Hypothesis generation with supporting context | `root_causes[]` |
| `fix_plan` | Actionable remediation plan | `fix_steps`, `risk_level`, `rollback_plan`, `test_plan` |
| `knowledge_gap` | Missing-knowledge backlog from weak grounding | `missing_topics`, `candidate_sources`, `ingestion_tasks` |
| `policy_compliance` | Policy-filtered strict answers only | `policy_verdict`, `exception_required` |
| `incident_commander` | Incident timeline and command plan | `incident_timeline`, `top_hypotheses`, `next_30_min_plan`, `status_update_draft` |
| `onboarding_tutor` | Guided teaching flow from KB evidence | `lesson_plan`, `quiz_questions`, `recommended_docs` |

## SSE contract

Existing event types are unchanged; payloads now include mode metadata:

- `agent_step`: includes `mode` and `step_kind`
- `done`: includes `agent_mode` and optional `mode_summary`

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
| `rag_verify_enabled` | `false` | Global verify node enable |
| `rag_verify_faithfulness_threshold` | `0.6` | Verification pass threshold |
| `rag_max_verify_passes` | `1` | Bounded verify loop |

## Observability

- `done.agent_mode`, `done.mode_summary`, `done.verification`
- `agent_step.mode`, `agent_step.step_kind`
- persisted in `agent_trace_json` for session history replay
