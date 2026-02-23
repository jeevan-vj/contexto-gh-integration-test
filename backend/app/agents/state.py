from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    message: str
    tenant_id: int
    project_id: int | None
    needs_clarification: bool
    clarification: str
    retrieved_chunks: list[dict[str, Any]]
    final_answer: dict[str, Any]
