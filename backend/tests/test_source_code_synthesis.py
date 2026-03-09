"""Tests for source-code-aware synthesis (evidence building + citation passthrough)."""

import json
from unittest.mock import MagicMock, patch

import pytest

from app.agents.synthesis import (
    _build_citations_from_ids,
    _build_evidence_with_ids,
    synthesis_node,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def source_code_chunks() -> list[dict]:
    return [
        {
            "id": "sc-chunk-1",
            "score": 0.92,
            "payload": {
                "chunk_text": "def process_payment(self, order_id, amount):\n    conn = self._get_connection()\n    payload = {'order_id': order_id}",
                "source_name": "payment_gateway.py",
                "source_type": "source_code",
                "source_url": "/api/documents/1/1/payment_gateway.py",
                "file_path": "payment_gateway.py",
                "start_line": 66,
                "end_line": 85,
                "language": "py",
                "tenant_id": "1",
                "project_id": "1",
                "metadata": {
                    "file_path": "payment_gateway.py",
                    "start_line": 66,
                    "end_line": 85,
                    "language": "py",
                },
            },
        },
        {
            "id": "doc-chunk-1",
            "score": 0.88,
            "payload": {
                "chunk_text": "PG-001 - Payment Timeout on High Traffic. Connection pool exhaustion when concurrent transactions exceed 500/second.",
                "source_name": "payment-known-issues.md",
                "source_type": "document",
                "page": None,
                "tenant_id": "1",
                "project_id": "1",
            },
        },
    ]


@pytest.fixture
def mixed_chunks(source_code_chunks) -> list[dict]:
    return source_code_chunks


# ---------------------------------------------------------------------------
# _build_evidence_with_ids
# ---------------------------------------------------------------------------

class TestBuildEvidenceWithIds:
    def test_source_code_evidence_has_code_fields(self, source_code_chunks):
        evidence, lookup = _build_evidence_with_ids(source_code_chunks)

        sc = evidence[0]
        assert sc["evidence_label"] == "source_code"
        assert sc["file_path"] == "payment_gateway.py"
        assert sc["start_line"] == 66
        assert sc["end_line"] == 85
        assert sc["language"] == "py"

    def test_document_evidence_has_no_code_fields(self, source_code_chunks):
        evidence, _ = _build_evidence_with_ids(source_code_chunks)

        doc = evidence[1]
        assert doc["evidence_label"] == "knowledge_base"
        assert "file_path" not in doc

    def test_source_code_snippet_longer(self, source_code_chunks):
        evidence, _ = _build_evidence_with_ids(source_code_chunks)
        sc_snippet_limit = 500
        assert len(evidence[0]["snippet"]) <= sc_snippet_limit

    def test_chunk_lookup_populated(self, source_code_chunks):
        _, lookup = _build_evidence_with_ids(source_code_chunks)
        assert "sc-chunk-1" in lookup
        assert "doc-chunk-1" in lookup


# ---------------------------------------------------------------------------
# _build_citations_from_ids
# ---------------------------------------------------------------------------

class TestBuildCitationsFromIds:
    def test_code_citation_includes_code_fields(self, source_code_chunks):
        _, lookup = _build_evidence_with_ids(source_code_chunks)
        citations = _build_citations_from_ids(["sc-chunk-1"], lookup, max_citations=5)

        assert len(citations) == 1
        c = citations[0]
        assert c["source_type"] == "source_code"
        assert c["file_path"] == "payment_gateway.py"
        assert c["start_line"] == 66
        assert c["end_line"] == 85
        assert c["language"] == "py"

    def test_doc_citation_no_code_fields(self, source_code_chunks):
        _, lookup = _build_evidence_with_ids(source_code_chunks)
        citations = _build_citations_from_ids(["doc-chunk-1"], lookup, max_citations=5)

        assert len(citations) == 1
        c = citations[0]
        assert c["source_type"] == "document"
        assert "file_path" not in c

    def test_mixed_citations(self, source_code_chunks):
        _, lookup = _build_evidence_with_ids(source_code_chunks)
        citations = _build_citations_from_ids(["sc-chunk-1", "doc-chunk-1"], lookup, max_citations=5)
        assert len(citations) == 2

    def test_deduplication(self, source_code_chunks):
        _, lookup = _build_evidence_with_ids(source_code_chunks)
        citations = _build_citations_from_ids(
            ["sc-chunk-1", "sc-chunk-1", "sc-chunk-1"], lookup, max_citations=5,
        )
        assert len(citations) == 1

    def test_max_citations_respected(self, source_code_chunks):
        _, lookup = _build_evidence_with_ids(source_code_chunks)
        citations = _build_citations_from_ids(
            ["sc-chunk-1", "doc-chunk-1"], lookup, max_citations=1,
        )
        assert len(citations) == 1


# ---------------------------------------------------------------------------
# synthesis_node (integration-level with mocked LLM)
# ---------------------------------------------------------------------------

class TestSynthesisNodeWithCode:
    @patch("app.agents.synthesis.get_settings")
    @patch("app.agents.synthesis.get_chat_llm_for_request")
    def test_synthesis_includes_code_citations(self, mock_llm_factory, mock_settings, source_code_chunks):
        settings = MagicMock()
        settings.rag_allow_general_knowledge = False
        settings.rag_require_citation_for_claims = True
        settings.rag_max_citations = 5
        settings.rag_max_prompt_chars = 30000
        settings.rag_synthesis_max_retries = 1
        settings.llm_provider = "openai"
        mock_settings.return_value = settings

        mock_response = MagicMock()
        mock_response.content = json.dumps({
            "answer": "The payment timeout is caused by pool_size=10 in payment_gateway.py. **File:** `payment_gateway.py` (lines 66-85)\\n\\n**SUGGESTED FIX:** Increase pool_size to 100.",
            "confidence": 0.92,
            "citation_ids": ["sc-chunk-1", "doc-chunk-1"],
            "has_sufficient_evidence": True,
        })
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = mock_response
        mock_llm_factory.return_value = mock_llm

        state = {
            "message": "Why are payments timing out?",
            "tenant_id": 1,
            "project_id": 1,
            "chat_history": [],
            "retrieved_chunks": source_code_chunks,
            "insufficient_evidence": False,
        }

        result = synthesis_node(state)
        answer = result["final_answer"]

        assert answer["confidence"] == 0.92
        assert len(answer["citations"]) == 2

        code_cit = next(c for c in answer["citations"] if c["source_type"] == "source_code")
        assert code_cit["file_path"] == "payment_gateway.py"
        assert code_cit["start_line"] == 66

        doc_cit = next(c for c in answer["citations"] if c["source_type"] == "document")
        assert "file_path" not in doc_cit
