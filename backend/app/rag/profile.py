"""RAG feature presets (staging / production profiles)."""

from __future__ import annotations

from app.config import Settings

RAG_PROFILES: dict[str, dict[str, bool | int | float]] = {
    "staging": {
        "rag_hybrid_search_enabled": True,
        "rag_reranker_enabled": True,
        "rag_kg_enabled": True,
        "rag_contextual_retrieval_enabled": True,
        "rag_grade_evidence_enabled": True,
        "rag_llm_grade_enabled": True,
        "rag_planner_enabled": True,
        "rag_agent_tools_enabled": True,
        "rag_verify_enabled": True,
        "rag_diversity_caps_enabled": True,
        "rag_recency_decay_enabled": True,
        "rag_context_graph_enabled": True,
    },
    "production": {
        "rag_hybrid_search_enabled": True,
        "rag_reranker_enabled": True,
        "rag_kg_enabled": False,
        "rag_context_graph_enabled": False,
        "rag_contextual_retrieval_enabled": True,
        "rag_grade_evidence_enabled": False,
        "mcp_require_api_key": True,
        "rag_diversity_caps_enabled": True,
        "rag_recency_decay_enabled": True,
    },
}


def apply_rag_profile(settings: Settings) -> Settings:
    """Apply named profile overrides after env-based Settings construction."""
    profile = settings.rag_profile.lower().strip()
    overrides = RAG_PROFILES.get(profile)
    if not overrides:
        return settings
    return settings.model_copy(update=overrides)
