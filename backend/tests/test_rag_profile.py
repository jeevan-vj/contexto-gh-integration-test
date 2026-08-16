"""TDD: RAG_PROFILE presets for staging/production."""

from app.rag.profile import RAG_PROFILES, apply_rag_profile
from app.config import Settings


class TestRagProfile:
    def test_default_profile_unchanged(self):
        s = Settings(
            rag_profile="default",
            rag_hybrid_search_enabled=False,
            rag_reranker_enabled=False,
            rag_kg_enabled=False,
        )
        out = apply_rag_profile(s)
        assert out.rag_hybrid_search_enabled is False
        assert out.rag_reranker_enabled is False
        assert out.rag_kg_enabled is False

    def test_staging_enables_hybrid_rerank_and_kg(self):
        s = Settings(
            rag_profile="staging",
            rag_hybrid_search_enabled=False,
            rag_reranker_enabled=False,
            rag_kg_enabled=False,
            rag_diversity_caps_enabled=False,
            rag_recency_decay_enabled=False,
        )
        out = apply_rag_profile(s)
        assert out.rag_hybrid_search_enabled is True
        assert out.rag_reranker_enabled is True
        assert out.rag_kg_enabled is True
        assert out.rag_contextual_retrieval_enabled is True
        assert out.rag_grade_evidence_enabled is True
        assert out.rag_diversity_caps_enabled is True
        assert out.rag_recency_decay_enabled is True
        assert out.rag_context_graph_enabled is True

    def test_production_enables_hybrid_rerank_not_kg(self):
        s = Settings(
            rag_profile="production",
            rag_kg_enabled=True,
            rag_diversity_caps_enabled=False,
            rag_recency_decay_enabled=False,
        )
        out = apply_rag_profile(s)
        assert out.rag_hybrid_search_enabled is True
        assert out.rag_reranker_enabled is True
        assert out.rag_kg_enabled is False
        assert out.rag_context_graph_enabled is False
        assert out.rag_contextual_retrieval_enabled is True
        assert out.rag_grade_evidence_enabled is False
        assert out.mcp_require_api_key is True
        assert out.rag_diversity_caps_enabled is True
        assert out.rag_recency_decay_enabled is True

    def test_profiles_documented(self):
        assert "staging" in RAG_PROFILES
        assert "production" in RAG_PROFILES
