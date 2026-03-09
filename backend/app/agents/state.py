from typing import Any, TypedDict


class ChatMessage(TypedDict):
    role: str  # "user" or "assistant"
    content: str


class AgentState(TypedDict, total=False):
    message: str
    tenant_id: int
    project_id: int | None
    chat_history: list[ChatMessage]
    attachments: list[dict[str, Any]]
    model_id: str | None
    needs_clarification: bool
    clarification: str
    retrieved_chunks: list[dict[str, Any]]
    insufficient_evidence: bool
    final_answer: dict[str, Any]
    node_timings: dict[str, float]
    error_node: str | None
    hybrid_search_used: bool
    rerank_used: bool
