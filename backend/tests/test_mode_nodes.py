from unittest.mock import MagicMock, patch

from app.agents.mode_nodes import (
    fix_plan_node,
    incident_commander_node,
    knowledge_gap_node,
    onboarding_tutor_node,
    policy_compliance_node,
    root_cause_node,
    route_after_mode_router,
    triage_node,
)
from app.agents.retrieval import retrieval_node
from app.agents.state import AgentState


class TestTriageMode:
    def test_triage_emits_followups_when_query_is_underspecified(self):
        state: AgentState = {"message": "payment broken", "tenant_id": 1, "agent_mode": "triage"}
        result = triage_node(state)
        assert result["needs_clarification"] is True
        assert "please answer" in result["clarification"].lower()
        assert len(result["mode_summary"]["next_questions"]) >= 3


class TestModeRouter:
    def test_router_sends_root_cause_mode(self):
        state: AgentState = {"agent_mode": "root_cause"}
        assert route_after_mode_router(state) == "root_cause"

    def test_router_sends_fix_plan_mode(self):
        state: AgentState = {"agent_mode": "fix_plan"}
        assert route_after_mode_router(state) == "fix_plan"


class TestModeOutputs:
    def test_root_cause_output_contains_hypotheses(self):
        state: AgentState = {
            "agent_mode": "root_cause",
            "final_answer": {
                "answer": "Investigating",
                "citations": [{"source_name": "runbook.md", "snippet": "db pool exhausted"}],
            },
        }
        result = root_cause_node(state)
        assert result["mode_summary"]["root_causes"]
        assert "root_causes" in result["final_answer"]

    def test_root_cause_hypothesis_is_a_sentence_not_a_markdown_dump(self):
        state: AgentState = {
            "agent_mode": "root_cause",
            "final_answer": {
                "answer": "Investigating",
                "citations": [
                    {
                        "source_name": "dr-restore-chg-1908.md",
                        "snippet": "## Direct cause\nThe DR snapshot restored 7.1.9 and MAX_CHANNELS=20. That is the outage.",
                    }
                ],
            },
        }
        result = root_cause_node(state)
        hypothesis = result["mode_summary"]["root_causes"][0]["hypothesis"]
        assert hypothesis == "The DR snapshot restored 7.1.9 and MAX_CHANNELS=20."
        assert not hypothesis.startswith("#")

    def test_fix_plan_output_contains_required_fields(self):
        state: AgentState = {"agent_mode": "fix_plan", "final_answer": {"answer": "Done", "citations": []}}
        result = fix_plan_node(state)
        summary = result["mode_summary"]
        assert "fix_steps" in summary
        assert "risk_level" in summary
        assert "rollback_plan" in summary
        assert "test_plan" in summary
        assert "previous snapshot" not in summary["rollback_plan"].lower()

    def test_fix_plan_uses_concrete_answer_steps(self):
        state: AgentState = {
            "agent_mode": "fix_plan",
            "final_answer": {
                "answer": (
                    "1. Deploy Alliance Access 7.2.4 before raising channels.\n"
                    "2. Set MAX_CHANNELS=80, RETRY_IDEMPOTENCY=true, and ACK_WAIT_SECONDS=45.\n"
                    "3. Run canary EOM-CANARY-4412 and hold pend_ack_depth at or below 25."
                ),
                "citations": [],
            },
        }
        result = fix_plan_node(state)
        steps = result["mode_summary"]["fix_steps"]
        assert steps[0].startswith("Deploy Alliance Access 7.2.4")
        assert "MAX_CHANNELS=80" in steps[1]
        assert "EOM-CANARY-4412" in steps[2]
        assert "previous snapshot" not in result["mode_summary"]["rollback_plan"].lower()

    @patch("app.agents.mode_nodes.get_settings")
    def test_knowledge_gap_output_contains_backlog_fields(self, mock_get_settings):
        mock_get_settings.return_value = MagicMock(rag_verify_faithfulness_threshold=0.7)
        state: AgentState = {
            "agent_mode": "knowledge_gap",
            "tenant_id": 1,
            "project_id": 2,
            "verification": {"faithfulness": 0.4, "unsupported_claims": ["No runbook for checkout error"]},
            "final_answer": {"answer": "Limited", "citations": []},
        }
        result = knowledge_gap_node(state)
        summary = result["mode_summary"]
        assert "missing_topics" in summary
        assert "candidate_sources" in summary
        assert "ingestion_tasks" in summary
        assert len(summary["ingestion_tasks"]) >= 1

    def test_policy_mode_strict_fallback_without_citations(self):
        state: AgentState = {
            "agent_mode": "policy_compliance",
            "final_answer": {"answer": "Guessing answer", "citations": [], "confidence": 0.8},
        }
        result = policy_compliance_node(state)
        assert result["mode_summary"]["policy_verdict"] == "insufficient_policy_evidence"
        assert result["mode_summary"]["exception_required"] is True
        assert result["final_answer"]["confidence"] == 0.0

    def test_incident_mode_outputs_required_fields(self):
        state: AgentState = {
            "agent_mode": "incident_commander",
            "final_answer": {"answer": "Investigating", "citations": []},
        }
        result = incident_commander_node(state)
        summary = result["mode_summary"]
        assert "incident_timeline" in summary
        assert "top_hypotheses" in summary
        assert "next_30_min_plan" in summary
        assert "status_update_draft" in summary

    def test_tutor_mode_outputs_required_fields(self):
        state: AgentState = {
            "agent_mode": "onboarding_tutor",
            "final_answer": {"answer": "Learn this", "citations": [{"source_name": "handbook.md"}]},
        }
        result = onboarding_tutor_node(state)
        summary = result["mode_summary"]
        assert "lesson_plan" in summary
        assert "quiz_questions" in summary
        assert "recommended_docs" in summary


class TestPolicyRetrieval:
    @patch("app.agents.retrieval.get_settings")
    @patch("app.agents.retrieval.search_chunks")
    @patch("app.agents.retrieval.get_embeddings")
    def test_policy_mode_filters_non_policy_chunks(self, mock_get_embeddings, mock_search_chunks, mock_get_settings):
        mock_get_settings.return_value = MagicMock(
            rag_hybrid_search_enabled=False,
            rag_reranker_enabled=False,
            rag_rerank_top_k=8,
            rag_rerank_candidate_multiplier=3,
            rag_top_k=8,
            rag_expansion_min_chunks=2,
            rag_expansion_score_threshold=0.6,
            rag_kg_enabled=False,
            rag_grade_evidence_enabled=False,
            rag_llm_grade_enabled=False,
            rag_agent_tools_enabled=False,
            rag_planner_enabled=False,
            rag_verify_enabled=False,
            agent_default_mode="pipeline",
        )
        mock_embeddings_instance = MagicMock()
        mock_embeddings_instance.embed_query.return_value = [0.1] * 1536
        mock_get_embeddings.return_value = mock_embeddings_instance
        mock_search_chunks.return_value = [
            {
                "id": "1",
                "score": 0.9,
                "payload": {"source_name": "policy_access.md", "source_type": "document", "chunk_text": "Must rotate keys"},
            },
            {
                "id": "2",
                "score": 0.8,
                "payload": {"source_name": "random_notes.md", "source_type": "document", "chunk_text": "FYI"},
            },
        ]
        state: AgentState = {"message": "what is the access policy", "tenant_id": 1, "agent_mode": "policy_compliance"}
        result = retrieval_node(state)
        assert len(result["retrieved_chunks"]) == 1
        assert result["retrieved_chunks"][0]["payload"]["source_name"] == "policy_access.md"
