from unittest.mock import MagicMock

from app.agents.modes import get_mode_capabilities, normalize_agent_mode


class TestAgentModeResolver:
    def test_normalize_defaults_to_pipeline(self):
        assert normalize_agent_mode(None, research_mode=False) == "pipeline"

    def test_normalize_uses_research_backcompat(self):
        assert normalize_agent_mode(None, research_mode=True) == "research"

    def test_normalize_accepts_known_mode(self):
        assert normalize_agent_mode("fix_plan", research_mode=False) == "fix_plan"

    def test_policy_mode_enables_strict_policy(self):
        settings = MagicMock(
            rag_planner_enabled=False,
            rag_agent_tools_enabled=False,
            rag_grade_evidence_enabled=False,
            rag_llm_grade_enabled=False,
            rag_verify_enabled=False,
            agent_default_mode="pipeline",
        )
        capabilities = get_mode_capabilities({"agent_mode": "policy_compliance"}, settings)
        assert capabilities["strict_policy"] is True
        assert capabilities["grade_enabled"] is True
        assert capabilities["verify_enabled"] is True
