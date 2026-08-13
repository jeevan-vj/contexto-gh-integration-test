"""RAG pipeline telemetry metrics for observability.

Collects per-request metrics from the agent graph execution and provides
summary statistics for dashboards and eval harnesses.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.logging import get_logger

logger = get_logger(__name__)


@dataclass
class PipelineMetrics:
    """Metrics collected from a single RAG pipeline execution."""

    node_timings: dict[str, float] = field(default_factory=dict)
    total_ms: float = 0.0

    # Retrieval
    retrieved_chunk_count: int = 0
    top_retrieval_score: float | None = None
    expansion_used: bool = False

    # Synthesis
    confidence: float = 0.0
    citation_count: int = 0
    citation_ids_from_llm: int = 0
    valid_citation_ids: int = 0
    retried: bool = False
    has_sufficient_evidence: bool = False

    # Source diversity
    evidence_source_types: list[str] = field(default_factory=list)

    # Hybrid search / re-ranking
    hybrid_search_used: bool = False
    rerank_used: bool = False
    rerank_provider: str | None = None
    pre_rerank_top_score: float | None = None
    post_rerank_top_score: float | None = None
    recency_decay_used: bool = False
    diversity_caps_used: bool = False

    # Error tracking
    error_node: str | None = None

    @property
    def citation_precision(self) -> float:
        """Fraction of LLM-returned citation IDs that mapped to real chunks."""
        if self.citation_ids_from_llm == 0:
            return 0.0
        return self.valid_citation_ids / self.citation_ids_from_llm

    @property
    def grounded(self) -> bool:
        """Whether the answer has at least one valid citation."""
        return self.valid_citation_ids > 0

    def log_summary(self) -> None:
        logger.info(
            "pipeline_metrics",
            total_ms=self.total_ms,
            node_timings=self.node_timings,
            chunk_count=self.retrieved_chunk_count,
            top_score=self.top_retrieval_score,
            expansion_used=self.expansion_used,
            confidence=self.confidence,
            citation_count=self.citation_count,
            citation_precision=round(self.citation_precision, 3),
            grounded=self.grounded,
            retried=self.retried,
            error_node=self.error_node,
            evidence_source_types=self.evidence_source_types,
            hybrid_search_used=self.hybrid_search_used,
            rerank_used=self.rerank_used,
            rerank_provider=self.rerank_provider,
            recency_decay_used=self.recency_decay_used,
            diversity_caps_used=self.diversity_caps_used,
        )


def extract_metrics(result: dict) -> PipelineMetrics:
    """Extract metrics from a completed graph execution result."""
    m = PipelineMetrics()

    m.node_timings = result.get("node_timings", {})
    m.total_ms = sum(m.node_timings.values())

    chunks = result.get("retrieved_chunks", [])
    m.retrieved_chunk_count = len(chunks)
    m.top_retrieval_score = chunks[0]["score"] if chunks else None

    final = result.get("final_answer", {})
    m.confidence = final.get("confidence", 0.0)
    m.citation_count = len(final.get("citations", []))
    m.has_sufficient_evidence = final.get("used_general_knowledge") is False and m.confidence > 0
    m.evidence_source_types = final.get("evidence_source_types", [])

    m.hybrid_search_used = result.get("hybrid_search_used", False)
    m.rerank_used = result.get("rerank_used", False)
    m.recency_decay_used = result.get("recency_decay_used", False)
    m.diversity_caps_used = result.get("diversity_caps_used", False)
    m.error_node = result.get("error_node")

    return m


@dataclass
class EvalResult:
    """Result of evaluating a single test case against the pipeline."""

    query: str
    expected_grounded: bool
    actual_grounded: bool
    expected_min_confidence: float
    actual_confidence: float
    expected_source_types: list[str]
    actual_source_types: list[str]
    latency_ms: float
    citation_count: int
    passed: bool


def evaluate_case(
    graph,
    *,
    query: str,
    tenant_id: int,
    project_id: int | None = None,
    expect_grounded: bool = True,
    expect_min_confidence: float = 0.5,
    expect_source_types: list[str] | None = None,
) -> EvalResult:
    """Run a single eval case through the graph and score it."""
    start = time.perf_counter()
    result = graph.invoke({
        "message": query,
        "tenant_id": tenant_id,
        "project_id": project_id,
        "chat_history": [],
    })
    latency_ms = round((time.perf_counter() - start) * 1000, 1)

    metrics = extract_metrics(result)
    actual_source_types = metrics.evidence_source_types or []

    source_type_match = True
    if expect_source_types:
        source_type_match = all(st in actual_source_types for st in expect_source_types)

    passed = (
        metrics.grounded == expect_grounded
        and metrics.confidence >= expect_min_confidence
        and source_type_match
    )

    return EvalResult(
        query=query,
        expected_grounded=expect_grounded,
        actual_grounded=metrics.grounded,
        expected_min_confidence=expect_min_confidence,
        actual_confidence=metrics.confidence,
        expected_source_types=expect_source_types or [],
        actual_source_types=actual_source_types,
        latency_ms=latency_ms,
        citation_count=metrics.citation_count,
        passed=passed,
    )
