"""Golden evaluation case loading and retrieval eval runner."""

from __future__ import annotations

import json
from pathlib import Path

from app.config import Settings, get_settings
from app.eval.metrics import aggregate_recall, citation_source_hit, recall_at_k
from app.llm import get_embeddings
from app.vectordb.search import search_chunks

GOLDEN_CASES_PATH = Path(__file__).resolve().parents[2] / "data" / "golden_eval_cases.json"


def load_golden_cases(path: Path | None = None) -> list[dict]:
    p = path or GOLDEN_CASES_PATH
    with p.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("golden_eval_cases.json must be a JSON array")
    return data


def run_retrieval_eval(
    *,
    tenant_id: int,
    project_id: int | None = None,
    settings: Settings | None = None,
    cases: list[dict] | None = None,
    k: int | None = None,
) -> dict:
    """Run retrieval-only eval; returns per-case results and aggregates."""
    if settings is None:
        settings = get_settings()
    if cases is None:
        cases = load_golden_cases()
    if k is None:
        k = settings.rag_top_k

    embeddings = get_embeddings(settings)
    results: list[dict] = []

    for case in cases:
        query = case["query"]
        expected = case.get("expected_source_substrings", [])
        vector = embeddings.embed_query(query)
        chunks = search_chunks(
            query_vector=vector,
            tenant_id=tenant_id,
            project_id=project_id,
            limit=k,
        )
        score = recall_at_k(chunks, expected, k=k)
        results.append(
            {
                "id": case.get("id", query[:32]),
                "query": query,
                "recall_at_k": score,
                "top_sources": [(c.get("payload") or {}).get("source_name") for c in chunks[:3]],
            }
        )

    return {
        "case_count": len(results),
        "mean_recall_at_k": aggregate_recall(results),
        "k": k,
        "cases": results,
    }


def eval_citations_for_case(citations: list[dict], case: dict) -> bool:
    return citation_source_hit(citations, case.get("expected_source_substrings", []))
