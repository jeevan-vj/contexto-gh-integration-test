from typing import Any, TypedDict


class ChatMessage(TypedDict):
    role: str  # "user" or "assistant"
    content: str


class AgentState(TypedDict, total=False):
    message: str
    tenant_id: int
    project_id: int | None
    chat_history: list[ChatMessage]
    needs_clarification: bool
    clarification: str
    retrieved_chunks: list[dict[str, Any]]
    final_answer: dict[str, Any]
