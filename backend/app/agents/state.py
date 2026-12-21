from typing import Any, TypedDict


class ChatMessage(TypedDict):
    role: str  # "user" or "assistant"
    content: str


class AgentState(TypedDict, total=False):
    message: str
    tenant_id: int | None
    project_id: int | None
    task_id: int | None
    scope_mode: str
    authorized_tenant_ids: list[int]
    searchable_tenant_ids: list[int]
    scope_labels: list[dict[str, Any]]
    skipped_scopes: list[dict[str, Any]]
    tenant_names: dict[int, str]
    project_names: dict[int, str]
    allowed_project_ids: list[int] | None
    chat_history: list[ChatMessage]
    attachments: list[dict[str, Any]]
    model_id: str | None
    agent_mode: str
    needs_clarification: bool
    clarification: str
    retrieved_chunks: list[dict[str, Any]]
    insufficient_evidence: bool
    final_answer: dict[str, Any]
    node_timings: dict[str, float]
    error_node: str | None
    error_detail: dict[str, Any] | None
    hybrid_search_used: bool
    rerank_used: bool
    rerank_degraded: bool
    recency_decay_used: bool
    diversity_caps_used: bool
    context_graph_used: bool
    context_graph_result_count: int
    context_graph_latency_ms: int
    context_graph_degraded: bool
    retrieve_pass: int
    evidence_weak: bool
    force_query_expansion: bool
    persona_prompt: str | None
    research_mode: bool
    suppress_clarification: bool
    tool_call_count: int
    sub_queries: list[str] | None
    rewritten_query: str | None
    grade_result: dict[str, Any] | None
    web_search_requested: bool
    web_search_used: bool
    web_search_result_count: int
    web_search_degraded: bool
    verification: dict[str, Any]
    verify_pass: int
    verification_needs_retry: bool
    agent_steps: list[dict[str, Any]]
    mode_summary: dict[str, Any]
