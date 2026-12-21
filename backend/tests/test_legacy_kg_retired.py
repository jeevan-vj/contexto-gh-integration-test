"""The Postgres LLM knowledge graph is retired. The Neo4j context graph stays."""

from __future__ import annotations

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def test_legacy_kg_package_and_flag_are_gone():
    assert not (BACKEND / "app" / "kg").exists()
    assert not (BACKEND / "app" / "background" / "tasks" / "kg.py").exists()
    hits: list[str] = []
    roots = [BACKEND / "app", BACKEND / "scripts"]
    for root in roots:
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "rag_kg_enabled" in text or "from app.kg" in text or "import app.kg" in text:
                hits.append(str(path.relative_to(BACKEND)))
    assert hits == []

    config = (BACKEND / "app" / "config.py").read_text(encoding="utf-8")
    assert "rag_context_graph_enabled" in config
    assert "rag_kg_enabled" not in config
