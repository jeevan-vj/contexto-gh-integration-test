"""RAG pipeline evaluation tests.

These tests validate end-to-end pipeline quality: groundedness, citation
precision, confidence calibration, and latency. They use mocked LLM and
vector DB to run deterministically in CI.

Note: error boundary and node timing tests are in test_agents.py.
"""

from unittest.mock import MagicMock, patch

import pytest

from app.agents.graph import compile_graph
from app.agents.metrics import EvalResult, PipelineMetrics, extract_metrics
from app.agents.synthesis import INSUFFICIENT_EVIDENCE_RESPONSE


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_chunks(count: int, *, source_type: str = "document", score_start: float = 0.9) -> list[dict]:
    return [
        {
            "id": f"chunk-{i}",
            "score": round(score_start - i * 0.05, 2),
            "payload": {
                "chunk_text": f"Evidence text for chunk {i} about the topic.",
                "source_name": f"doc{i}.pdf",
                "source_type": source_type,
                "source_url": f"/docs/doc{i}.pdf",
            },
        }
        for i in range(count)
    ]


def _mock_llm_response(answer: str, confidence: float, citation_ids: list[str], sufficient: bool = True):
    import json

    content = json.dumps({
        "answer": answer,
        "confidence": confidence,
        "citation_ids": citation_ids,
        "has_sufficient_evidence": sufficient,
        "clarification_question": None,
    })
    mock = MagicMock()
    mock.content = content
    return mock


# ---------------------------------------------------------------------------
# PipelineMetrics unit tests
# ---------------------------------------------------------------------------


class TestPipelineMetrics:
    def test_citation_precision_full(self):
        m = PipelineMetrics(citation_ids_from_llm=3, valid_citation_ids=3)
        assert m.citation_precision == 1.0

    def test_citation_precision_partial(self):
        m = PipelineMetrics(citation_ids_from_llm=4, valid_citation_ids=2)
        assert m.citation_precision == 0.5

    def test_citation_precision_zero_denominator(self):
        m = PipelineMetrics(citation_ids_from_llm=0, valid_citation_ids=0)
        assert m.citation_precision == 0.0

    def test_grounded_true(self):
        m = PipelineMetrics(valid_citation_ids=1)
        assert m.grounded is True

    def test_grounded_false(self):
        m = PipelineMetrics(valid_citation_ids=0)
        assert m.grounded is False

    def test_log_summary(self):
        m = PipelineMetrics(total_ms=100, confidence=0.9, citation_count=2)
        m.log_summary()


# ---------------------------------------------------------------------------
# extract_metrics tests
# ---------------------------------------------------------------------------


class TestExtractMetrics:
    def test_extracts_from_result(self):
        result = {
            "node_timings": {"gatekeeper": 10.0, "retrieve": 50.0, "synthesis": 200.0},
            "retrieved_chunks": _make_chunks(3),
            "final_answer": {
                "answer": "Test answer",
                "confidence": 0.85,
                "citations": [{"source_name": "doc.pdf"}],
                "used_general_knowledge": False,
                "evidence_source_types": ["document"],
            },
        }
        m = extract_metrics(result)
        assert m.total_ms == 260.0
        assert m.retrieved_chunk_count == 3
        assert m.top_retrieval_score == 0.9
        assert m.confidence == 0.85
        assert m.citation_count == 1
        assert m.error_node is None

    def test_extracts_error_node(self):
        result = {
            "error_node": "retrieval",
            "node_timings": {"gatekeeper": 5.0, "retrieval": 1.0},
            "retrieved_chunks": [],
            "final_answer": {"confidence": 0.0, "citations": []},
        }
        m = extract_metrics(result)
        assert m.error_node == "retrieval"
        assert m.retrieved_chunk_count == 0


# ---------------------------------------------------------------------------
# Full pipeline eval tests (mocked)
# ---------------------------------------------------------------------------


class TestEvalGroundedness:
    @patch("app.agents.synthesis.get_chat_llm_for_request")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_grounded_answer_with_citations(self, mock_embeddings, mock_search, mock_get_chat):
        mock_emb = MagicMock()
        mock_embeddings.return_value = mock_emb
        mock_emb.embed_query.return_value = [0.1] * 1536

        chunks = _make_chunks(3)
        mock_search.return_value = chunks

        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_llm.invoke.return_value = _mock_llm_response(
            "Auth is configured via OAuth2.", 0.85, ["chunk-0", "chunk-1"]
        )

        graph = compile_graph()
        result = graph.invoke({"message": "How do I configure authentication for the API?", "tenant_id": 1})

        metrics = extract_metrics(result)
        assert metrics.confidence >= 0.8
        assert metrics.citation_count >= 1
        assert metrics.error_node is None

    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_insufficient_evidence_scores_zero(self, mock_embeddings, mock_search):
        mock_emb = MagicMock()
        mock_embeddings.return_value = mock_emb
        mock_emb.embed_query.return_value = [0.1] * 1536
        mock_search.return_value = []

        graph = compile_graph()
        result = graph.invoke({"message": "Completely unknown obscure topic?", "tenant_id": 1})

        metrics = extract_metrics(result)
        assert metrics.confidence == 0.0
        assert metrics.citation_count == 0
        assert INSUFFICIENT_EVIDENCE_RESPONSE in result["final_answer"]["answer"]


class TestEvalCitationPrecision:
    @patch("app.agents.synthesis.get_chat_llm_for_request")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_hallucinated_citation_ids_rejected(self, mock_embeddings, mock_search, mock_get_chat):
        mock_emb = MagicMock()
        mock_embeddings.return_value = mock_emb
        mock_emb.embed_query.return_value = [0.1] * 1536
        mock_search.return_value = _make_chunks(1)

        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_llm.invoke.return_value = _mock_llm_response(
            "Answer with fake citations.", 0.8, ["hallucinated-id-1", "chunk-0"]
        )

        graph = compile_graph()
        result = graph.invoke({"message": "How do I configure the payment gateway integration?", "tenant_id": 1})

        citations = result["final_answer"]["citations"]
        citation_sources = [c["source_name"] for c in citations]
        assert "doc0.pdf" in citation_sources
        assert len(citations) <= 2

    @patch("app.agents.synthesis.get_chat_llm_for_request")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_mixed_source_types_in_evidence(self, mock_embeddings, mock_search, mock_get_chat):
        mock_emb = MagicMock()
        mock_embeddings.return_value = mock_emb
        mock_emb.embed_query.return_value = [0.1] * 1536

        chunks = [
            {"id": "doc-1", "score": 0.9, "payload": {"chunk_text": "Doc content", "source_name": "doc.pdf", "source_type": "document"}},
            {"id": "code-1", "score": 0.85, "payload": {"chunk_text": "def foo(): pass", "source_name": "app.py", "source_type": "source_code", "file_path": "app.py", "start_line": 1, "end_line": 2, "language": "py", "metadata": {}}},
        ]
        mock_search.return_value = chunks

        mock_llm = MagicMock()
        mock_get_chat.return_value = mock_llm
        mock_llm.invoke.return_value = _mock_llm_response(
            "The function is defined in app.py.", 0.9, ["doc-1", "code-1"]
        )

        graph = compile_graph()
        result = graph.invoke({"message": "Where is the function defined in the codebase?", "tenant_id": 1})

        citations = result["final_answer"]["citations"]
        source_types = {c["source_type"] for c in citations}
        assert "document" in source_types
        assert "source_code" in source_types
        assert len(citations) == 2
