"""R7/R8: source diversity caps + source-type-aware recency decay."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from app.agents.ranking import (
    DEFAULT_RECENCY_HALF_LIVES_DAYS,
    apply_diversity_caps,
    apply_recency_decay,
    parse_half_lives_json,
)
from app.agents.rerank import rerank_node
from app.agents.state import AgentState
from app.config import Settings
from app.rag.profile import apply_rag_profile


def _chunk(
    cid: str,
    *,
    score: float = 0.9,
    source_name: str = "doc.md",
    source_type: str = "document",
    source_updated_at: int | None = None,
    created_at: int | None = None,
    rerank_score: float | None = None,
) -> dict:
    payload: dict = {
        "source_name": source_name,
        "source_type": source_type,
        "chunk_text": f"text-{cid}",
    }
    if source_updated_at is not None:
        payload["source_updated_at"] = source_updated_at
    if created_at is not None:
        payload["created_at"] = created_at
    item: dict = {"id": cid, "score": score, "payload": payload}
    if rerank_score is not None:
        item["rerank_score"] = rerank_score
    return item


class TestDiversityCaps:
    def test_disabled_is_identity(self):
        chunks = [_chunk(f"c{i}", source_name="same.md") for i in range(6)]
        out = apply_diversity_caps(chunks, max_per_name=2, max_per_type=4, enabled=False)
        assert out == chunks

    def test_max_per_source_name(self):
        chunks = [
            _chunk(f"a{i}", score=1.0 - i * 0.01, source_name="same.md", source_type="document")
            for i in range(6)
        ] + [
            _chunk("b0", score=0.5, source_name="other.md", source_type="document"),
        ]
        out = apply_diversity_caps(chunks, max_per_name=2, max_per_type=10, enabled=True)
        same = [c for c in out if c["payload"]["source_name"] == "same.md"]
        other = [c for c in out if c["payload"]["source_name"] == "other.md"]
        assert len(same) == 2
        assert {c["id"] for c in same} == {"a0", "a1"}
        assert len(other) == 1

    def test_max_per_source_type(self):
        chunks = [
            _chunk(f"s{i}", score=1.0 - i * 0.01, source_name=f"n{i}.md", source_type="slack_message")
            for i in range(6)
        ]
        out = apply_diversity_caps(chunks, max_per_name=10, max_per_type=4, enabled=True)
        assert len(out) == 4
        assert [c["id"] for c in out] == ["s0", "s1", "s2", "s3"]

    def test_prefers_rerank_score_ordering(self):
        chunks = [
            _chunk("low", score=0.99, rerank_score=0.1, source_name="a.md"),
            _chunk("high", score=0.1, rerank_score=0.99, source_name="a.md"),
            _chunk("mid", score=0.5, rerank_score=0.5, source_name="a.md"),
        ]
        out = apply_diversity_caps(chunks, max_per_name=2, max_per_type=10, enabled=True)
        assert [c["id"] for c in out] == ["high", "mid"]

    def test_empty_source_name_uses_chunk_id(self):
        chunks = [
            _chunk("x1", source_name="", source_type="document"),
            _chunk("x2", source_name="", source_type="document"),
            _chunk("x3", source_name="", source_type="document"),
        ]
        out = apply_diversity_caps(chunks, max_per_name=1, max_per_type=10, enabled=True)
        assert len(out) == 3


class TestRecencyDecay:
    def test_disabled_is_identity(self):
        now = datetime(2026, 8, 13, tzinfo=UTC)
        chunks = [_chunk("c1", score=0.8, source_type="slack_message", source_updated_at=int(now.timestamp()))]
        out = apply_recency_decay(
            chunks,
            now=now,
            half_lives=DEFAULT_RECENCY_HALF_LIVES_DAYS,
            enabled=False,
        )
        assert out[0]["score"] == 0.8
        assert "recency_factor" not in out[0]

    def test_newer_slack_ranks_above_older(self):
        now = datetime(2026, 8, 13, tzinfo=UTC)
        recent_ts = int((now - timedelta(days=1)).timestamp())
        old_ts = int((now - timedelta(days=60)).timestamp())
        chunks = [
            _chunk("old", score=0.9, source_type="slack_message", source_name="a", source_updated_at=old_ts),
            _chunk("new", score=0.9, source_type="slack_message", source_name="b", source_updated_at=recent_ts),
        ]
        out = apply_recency_decay(
            chunks,
            now=now,
            half_lives=DEFAULT_RECENCY_HALF_LIVES_DAYS,
            enabled=True,
        )
        assert out[0]["id"] == "new"
        assert out[0]["score"] > out[1]["score"]
        assert out[0]["recency_factor"] > out[1]["recency_factor"]

    def test_document_half_life_zero_unchanged(self):
        now = datetime(2026, 8, 13, tzinfo=UTC)
        old_ts = int((now - timedelta(days=1000)).timestamp())
        chunks = [
            _chunk("doc", score=0.77, source_type="document", source_updated_at=old_ts),
        ]
        out = apply_recency_decay(
            chunks,
            now=now,
            half_lives=DEFAULT_RECENCY_HALF_LIVES_DAYS,
            enabled=True,
        )
        assert out[0]["score"] == 0.77
        assert out[0]["recency_factor"] == 1.0

    def test_missing_timestamp_no_decay(self):
        now = datetime(2026, 8, 13, tzinfo=UTC)
        chunks = [_chunk("c1", score=0.55, source_type="slack_message")]
        out = apply_recency_decay(
            chunks,
            now=now,
            half_lives=DEFAULT_RECENCY_HALF_LIVES_DAYS,
            enabled=True,
        )
        assert out[0]["score"] == 0.55
        assert out[0]["recency_factor"] == 1.0

    def test_falls_back_to_created_at(self):
        now = datetime(2026, 8, 13, tzinfo=UTC)
        recent_ts = int((now - timedelta(days=2)).timestamp())
        chunks = [
            _chunk("c1", score=1.0, source_type="slack_message", created_at=recent_ts),
        ]
        out = apply_recency_decay(
            chunks,
            now=now,
            half_lives=DEFAULT_RECENCY_HALF_LIVES_DAYS,
            enabled=True,
        )
        assert 0 < out[0]["recency_factor"] < 1.0
        assert out[0]["score"] < 1.0

    def test_parse_half_lives_json_override(self):
        parsed = parse_half_lives_json('{"slack_message": 7}')
        assert parsed["slack_message"] == 7.0
        # defaults preserved for unspecified keys
        assert parsed["document"] == 0.0


class TestRerankNodeDiversityWiring:
    @patch("app.agents.rerank.get_settings")
    def test_applies_caps_when_reranker_disabled(self, mock_settings):
        mock_settings.return_value = MagicMock(
            rag_reranker_enabled=False,
            rag_diversity_caps_enabled=True,
            rag_diversity_max_per_source_name=2,
            rag_diversity_max_per_source_type=10,
        )
        chunks = [
            _chunk(f"c{i}", score=1.0 - i * 0.01, source_name="same.md")
            for i in range(5)
        ]
        state: AgentState = {"message": "q", "tenant_id": 1, "retrieved_chunks": chunks}
        result = rerank_node(state)
        assert result["diversity_caps_used"] is True
        assert len(result["retrieved_chunks"]) == 2

    @patch("app.agents.rerank.rerank_chunks")
    @patch("app.agents.rerank.get_settings")
    def test_applies_caps_after_rerank(self, mock_settings, mock_rerank):
        mock_settings.return_value = MagicMock(
            rag_reranker_enabled=True,
            rag_reranker_provider="flashrank",
            rag_rerank_top_k=8,
            rag_diversity_caps_enabled=True,
            rag_diversity_max_per_source_name=1,
            rag_diversity_max_per_source_type=10,
        )
        chunks = [
            _chunk("a", score=0.9, rerank_score=0.9, source_name="same.md"),
            _chunk("b", score=0.8, rerank_score=0.8, source_name="same.md"),
            _chunk("c", score=0.7, rerank_score=0.7, source_name="other.md"),
        ]
        mock_rerank.return_value = chunks
        state: AgentState = {"message": "q", "tenant_id": 1, "retrieved_chunks": chunks}
        result = rerank_node(state)
        assert result["rerank_used"] is True
        assert result["diversity_caps_used"] is True
        assert [c["id"] for c in result["retrieved_chunks"]] == ["a", "c"]


class TestRetrievalNodeRecencyWiring:
    @patch("app.agents.retrieval.get_mode_capabilities", return_value={"strict_policy": False})
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    @patch("app.agents.retrieval.get_settings")
    def test_applies_recency_after_boost(self, mock_settings, mock_embed, mock_search, _caps):
        now = datetime(2026, 8, 13, tzinfo=UTC)
        recent_ts = int((now - timedelta(days=1)).timestamp())
        old_ts = int((now - timedelta(days=60)).timestamp())
        settings = MagicMock(
            rag_hybrid_search_enabled=False,
            rag_reranker_enabled=False,
            rag_top_k=8,
            rag_kg_enabled=False,
            rag_expansion_score_threshold=0.0,
            rag_expansion_min_chunks=0,
            rag_recency_decay_enabled=True,
            rag_recency_half_lives_json="",
        )
        mock_settings.return_value = settings
        mock_embed.return_value.embed_query.return_value = [0.1] * 8
        mock_search.return_value = [
            _chunk("old", score=0.9, source_type="slack_message", source_name="a", source_updated_at=old_ts),
            _chunk("new", score=0.9, source_type="slack_message", source_name="b", source_updated_at=recent_ts),
        ]

        from app.agents.ranking import apply_recency_decay as real_apply
        from app.agents.retrieval import retrieval_node

        def _apply(chunks, **kwargs):
            return real_apply(
                chunks,
                now=now,
                half_lives=kwargs.get("half_lives") or DEFAULT_RECENCY_HALF_LIVES_DAYS,
                enabled=kwargs.get("enabled", True),
            )

        with patch("app.agents.retrieval.apply_recency_decay", side_effect=_apply):
            result = retrieval_node(
                {
                    "message": "timeout",
                    "tenant_id": 1,
                    "project_id": 1,
                    "chat_history": [],
                    "agent_mode": "pipeline",
                }
            )

        assert result["recency_decay_used"] is True
        assert result["retrieved_chunks"][0]["id"] == "new"


class TestRagProfileRankingFlags:
    def test_default_leaves_ranking_flags_off(self):
        s = Settings(
            rag_profile="default",
            rag_diversity_caps_enabled=False,
            rag_recency_decay_enabled=False,
        )
        out = apply_rag_profile(s)
        assert out.rag_diversity_caps_enabled is False
        assert out.rag_recency_decay_enabled is False

    def test_staging_enables_diversity_and_recency(self):
        s = Settings(
            rag_profile="staging",
            rag_diversity_caps_enabled=False,
            rag_recency_decay_enabled=False,
        )
        out = apply_rag_profile(s)
        assert out.rag_diversity_caps_enabled is True
        assert out.rag_recency_decay_enabled is True

    def test_production_enables_diversity_and_recency(self):
        s = Settings(
            rag_profile="production",
            rag_diversity_caps_enabled=False,
            rag_recency_decay_enabled=False,
        )
        out = apply_rag_profile(s)
        assert out.rag_diversity_caps_enabled is True
        assert out.rag_recency_decay_enabled is True
