"""Opt-in Apex graph evaluation with local Ollama models and an ephemeral index."""

import json
import os
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

import pytest
from qdrant_client import QdrantClient, models

from app.agents.graph import compile_graph
from app.config import Settings, get_settings
from app.ingestion.common import chunk_text
from app.llm import get_embeddings
from scripts import e2e_enterprise_msp as msp

MODEL = os.environ.get("CONTEXTO_APEX_LOCAL_MODEL")
pytestmark = pytest.mark.skipif(
    not MODEL, reason="Set CONTEXTO_APEX_LOCAL_MODEL to an installed Ollama model"
)
CASES = json.loads(msp.EXPECTED_PATH.read_text())["queries"]


@pytest.fixture(scope="module")
def local_apex():
    manifest = json.loads(msp.MANIFEST_PATH.read_text())
    tenants = {t["key"]: i for i, t in enumerate(manifest["tenants"], 1)}
    projects = {
        (p["tenant_key"], p["key"]): i for i, p in enumerate(manifest["projects"], 1)
    }
    personas = {
        projects[p["tenant_key"], p["key"]]: p["persona_prompt"]
        for p in manifest["projects"]
    }
    with patch.dict(os.environ, {}, clear=True):
        settings = Settings(
            _env_file=None,
            database_url="sqlite:///:memory:",
            llm_provider="ollama",
            embedding_provider="ollama",
            ollama_base_url="http://127.0.0.1:11434",
            ollama_chat_model=MODEL,
            embedding_cache_enabled=False,
        )
    index = QdrantClient(":memory:")
    try:
        with (
            patch.dict(vars(get_settings()), vars(settings)),
            patch("app.vectordb.search.get_qdrant_client", return_value=index),
        ):
            payloads = []
            for row in manifest["ingest"]:
                tenant, project = msp.resolve_scope(row, tenants, projects)
                path = (msp.ROOT / row["path"]).resolve()
                assert path.is_relative_to(msp.SCENARIO_DIR.resolve())
                for text in chunk_text(path.read_text()):
                    payload = {
                        "tenant_id": str(tenant),
                        "project_id": str(project),
                        "chunk_text": text,
                        "source_type": row["kind"],
                        "source_name": path.name,
                    }
                    if row["kind"] == "source_code":
                        payload["file_path"] = path.name
                    payloads.append(payload)
            vectors = get_embeddings(settings).embed_documents(
                [p["chunk_text"] for p in payloads]
            )
            index.create_collection(
                settings.qdrant_collection,
                vectors_config=models.VectorParams(
                    size=len(vectors[0]), distance=models.Distance.COSINE
                ),
            )
            index.upsert(
                settings.qdrant_collection,
                points=[
                    models.PointStruct(
                        id=str(uuid5(NAMESPACE_URL, f"apex:{i}")),
                        vector=vector,
                        payload=payload,
                    )
                    for i, (vector, payload) in enumerate(
                        zip(vectors, payloads, strict=True)
                    )
                ],
            )
            yield compile_graph(), tenants, projects, personas
    finally:
        index.close()


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_apex_local_graph(local_apex, case):
    graph, tenants, projects, personas = local_apex
    tenant, project = msp.resolve_scope(case, tenants, projects)
    state = graph.invoke(
        {
            "message": case["query"],
            "tenant_id": tenant,
            "project_id": project,
            "agent_mode": case["agent_mode"],
            "persona_prompt": personas[project],
            "chat_history": [],
        }
    )
    assert not state.get("error_node"), state.get("error_node")
    for chunk in state.get("retrieved_chunks", []):
        assert chunk["payload"]["tenant_id"] == str(tenant)
        assert chunk["payload"]["project_id"] == str(project)
    final = state["final_answer"]
    grade = msp.evaluate_query(
        case, {**final, "ok": True, "tenant_id": tenant, "project_id": project}
    )
    assert grade["passed"], json.dumps(
        {
            "grade": grade,
            "retrieved": [
                c["payload"]["source_name"] for c in state.get("retrieved_chunks", [])
            ],
            "cited": [c["source_name"] for c in final["citations"]],
            "answer": final["answer"],
        },
        indent=2,
    )
