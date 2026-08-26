from app.context_graph.ab_eval import run_ab_eval
from app.context_graph.store import InMemoryContextGraphStore


def test_ab_eval_memory_path_records_offline_store(tmp_path):
    out = tmp_path / "ab.json"
    payload = run_ab_eval(live_neo4j=False, out_path=out)
    assert payload["neo4j_live"] is False
    assert payload["store"] == "memory"
    assert payload["vector_plus_graph"]["includes_prior_resolution"] is True
    assert payload["vector_plus_graph"]["includes_code_evidence"] is True
    assert payload["vector_plus_graph"]["includes_pr"] is True
    assert out.is_file()


def test_ab_eval_live_branch_records_neo4j_live():
    store = InMemoryContextGraphStore()
    payload = run_ab_eval(live_neo4j=True, store=store, out_path=None)
    assert payload["neo4j_live"] is True
    assert payload["store"] == "neo4j"
    assert payload["vector_plus_graph"]["includes_prior_resolution"] is True
    assert payload["vector_plus_graph"]["includes_code_evidence"] is True
    assert "c-foreign" not in payload["vector_plus_graph"]["chunk_ids"]
