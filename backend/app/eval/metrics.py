"""Pure metrics for retrieval and citation evaluation."""

from __future__ import annotations


def source_matches_expectations(chunk: dict, expected_source_substrings: list[str]) -> bool:
    if not expected_source_substrings:
        return True
    source_name = (chunk.get("payload") or {}).get("source_name", "") or ""
    lower = source_name.lower()
    return any(sub.lower() in lower for sub in expected_source_substrings)


def recall_at_k(retrieved_chunks: list[dict], expected_source_substrings: list[str], *, k: int) -> float:
    """1.0 if any top-k chunk matches expected source substrings, else 0.0."""
    if not expected_source_substrings:
        return 1.0
    top = retrieved_chunks[:k]
    for chunk in top:
        if source_matches_expectations(chunk, expected_source_substrings):
            return 1.0
    return 0.0


def citation_source_hit(citations: list[dict], expected_source_substrings: list[str]) -> bool:
    if not expected_source_substrings:
        return True
    for citation in citations:
        name = (citation.get("source_name") or "").lower()
        if any(sub.lower() in name for sub in expected_source_substrings):
            return True
    return False


def aggregate_recall(cases: list[dict]) -> float:
    """Mean per-case recall@k from eval result rows."""
    if not cases:
        return 0.0
    return sum(c["recall_at_k"] for c in cases) / len(cases)


def aggregate_citation_hit_rate(cases: list[dict]) -> float:
    if not cases:
        return 0.0
    return sum(1.0 for c in cases if c.get("citation_hit")) / len(cases)
