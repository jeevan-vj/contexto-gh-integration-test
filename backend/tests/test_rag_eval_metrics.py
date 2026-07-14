"""TDD: RAG golden-set evaluation metrics."""

from app.eval.metrics import (
    citation_source_hit,
    recall_at_k,
    source_matches_expectations,
)


class TestSourceMatches:
    def test_matches_substring_in_source_name(self):
        chunk = {"payload": {"source_name": "payment-gateway-known-issues.md"}}
        assert source_matches_expectations(chunk, ["payment", "gateway"])

    def test_no_match(self):
        chunk = {"payload": {"source_name": "inventory.md"}}
        assert not source_matches_expectations(chunk, ["payment"])

    def test_empty_expectations_always_matches(self):
        chunk = {"payload": {"source_name": "anything.pdf"}}
        assert source_matches_expectations(chunk, [])


class TestRecallAtK:
    def test_hit_when_expected_source_in_top_k(self):
        chunks = [
            {"payload": {"source_name": "unrelated.txt"}},
            {"payload": {"source_name": "order-management-spec.md"}},
        ]
        assert recall_at_k(chunks, ["order"], k=5) == 1.0

    def test_miss_when_not_in_top_k(self):
        chunks = [{"payload": {"source_name": "unrelated.txt"}}]
        assert recall_at_k(chunks, ["payment"], k=5) == 0.0

    def test_respects_k_limit(self):
        chunks = [
            {"payload": {"source_name": "a.md"}},
            {"payload": {"source_name": "payment-spec.md"}},
        ]
        assert recall_at_k(chunks, ["payment"], k=1) == 0.0


class TestCitationHit:
    def test_citation_matches_expected(self):
        citations = [{"source_name": "checkout-flow-kt.md", "snippet": "..."}]
        assert citation_source_hit(citations, ["checkout"]) is True

    def test_citation_miss(self):
        citations = [{"source_name": "inventory.md", "snippet": "..."}]
        assert citation_source_hit(citations, ["payment"]) is False
