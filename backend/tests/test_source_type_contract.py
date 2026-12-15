"""Citation source types must stay aligned across the backend schema, synthesis labels and the frontend union."""

import re
from pathlib import Path
from typing import get_args

import pytest

from app.agents.synthesis import _build_evidence_with_ids
from app.models.schemas import Citation

FRONTEND_TYPES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "types" / "index.ts"

BACKEND_SOURCE_TYPES = set(get_args(Citation.model_fields["source_type"].annotation))

# Generic uploads intentionally share the default synthesis label.
KNOWLEDGE_BASE_SOURCE_TYPES = {"document", "video", "email"}


def _frontend_citation_source_types() -> set[str]:
    source = FRONTEND_TYPES.read_text()
    citation_block = re.search(r"export type Citation = \{(.*?)\n\};", source, re.DOTALL)
    assert citation_block, "Citation type not found in frontend/src/types/index.ts"
    union = re.search(r"source_type:(.*?);", citation_block.group(1), re.DOTALL)
    assert union, "Citation.source_type not found in frontend/src/types/index.ts"
    return set(re.findall(r'"([a-z_]+)"', union.group(1)))


def test_frontend_citation_union_matches_backend_literal() -> None:
    assert _frontend_citation_source_types() == BACKEND_SOURCE_TYPES


@pytest.mark.parametrize("source_type", sorted(BACKEND_SOURCE_TYPES - KNOWLEDGE_BASE_SOURCE_TYPES))
def test_connector_source_type_has_synthesis_evidence_label(source_type: str) -> None:
    evidence, _ = _build_evidence_with_ids(
        [{"id": "chunk-1", "payload": {"source_type": source_type, "source_name": "x", "text": "y"}}]
    )

    assert evidence[0]["evidence_label"] != "knowledge_base"
