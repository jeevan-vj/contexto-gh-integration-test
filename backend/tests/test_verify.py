"""TDD: verify node for claim-groundedness loop (VA1)."""

from unittest.mock import MagicMock, patch

from app.agents.state import AgentState
from app.agents.verify import _strip_unsupported_claims, route_after_verify, verify_node


class TestVerifyNode:
    @patch("app.agents.verify.get_settings")
    def test_passthrough_when_disabled(self, mock_get_settings):
        mock_get_settings.return_value = MagicMock(
            rag_verify_enabled=False,
            rag_verify_faithfulness_threshold=0.6,
            rag_max_verify_passes=1,
        )
        state: AgentState = {
            "message": "What is auth flow?",
            "verify_pass": 0,
            "final_answer": {"answer": "Answer", "confidence": 0.8, "citations": []},
        }

        result = verify_node(state)

        assert result["verification"]["enabled"] is False
        assert result["verification"]["faithfulness"] == 1.0
        assert result.get("verification_needs_retry") is False

    @patch("app.agents.verify.get_chat_llm_for_request")
    @patch("app.agents.verify.get_settings")
    def test_sets_retry_when_unfaithful_and_budget_remaining(self, mock_get_settings, mock_get_chat_llm):
        mock_get_settings.return_value = MagicMock(
            rag_verify_enabled=True,
            rag_verify_faithfulness_threshold=0.7,
            rag_max_verify_passes=2,
        )
        llm = MagicMock()
        mock_get_chat_llm.return_value = llm
        llm.invoke.return_value = MagicMock(
            content='{"faithfulness": 0.2, "supported": [], "unsupported": ["Refund window is 60 days."]}'
        )
        state: AgentState = {
            "message": "What is refund policy?",
            "model_id": None,
            "verify_pass": 0,
            "final_answer": {
                "answer": "Refund window is 60 days.",
                "confidence": 0.9,
                "citations": [{"source_name": "policy.md", "snippet": "Refund is 30 days."}],
            },
        }

        result = verify_node(state)

        assert result["verification"]["enabled"] is True
        assert result["verification"]["faithfulness"] == 0.2
        assert result["verification"]["unsupported_claims"] == ["Refund window is 60 days."]
        assert result["verification_needs_retry"] is True
        assert result["verify_pass"] == 1
        assert "Refund window is 60 days" in (result.get("rewritten_query") or "")

    @patch("app.agents.verify.get_chat_llm_for_request")
    @patch("app.agents.verify.get_settings")
    def test_object_unsupported_claim_is_text(self, mock_get_settings, mock_get_chat_llm):
        mock_get_settings.return_value = MagicMock(
            rag_verify_enabled=True,
            rag_verify_faithfulness_threshold=0.7,
            rag_max_verify_passes=2,
        )
        llm = MagicMock()
        mock_get_chat_llm.return_value = llm
        llm.invoke.return_value = MagicMock(
            content='{"faithfulness": 0.2, "supported": [], "unsupported": [{"claim": "Window is 30 seconds."}]}'
        )
        state: AgentState = {
            "message": "What window was approved?",
            "model_id": None,
            "verify_pass": 0,
            "final_answer": {
                "answer": "Window is 30 seconds.",
                "confidence": 0.9,
                "citations": [{"source_name": "known-issues.md", "snippet": "window 300"}],
            },
        }

        result = verify_node(state)

        assert result["verification"]["unsupported_claims"] == ["Window is 30 seconds."]
        assert "Window is 30 seconds" in (result.get("rewritten_query") or "")

    @patch("app.agents.verify.get_chat_llm_for_request")
    @patch("app.agents.verify.get_settings")
    def test_strips_unsupported_claims_when_retry_budget_exhausted(self, mock_get_settings, mock_get_chat_llm):
        mock_get_settings.return_value = MagicMock(
            rag_verify_enabled=True,
            rag_verify_faithfulness_threshold=0.6,
            rag_max_verify_passes=1,
        )
        llm = MagicMock()
        mock_get_chat_llm.return_value = llm
        llm.invoke.return_value = MagicMock(
            content='{"faithfulness": 0.3, "supported": [], "unsupported": ["OAuth uses API keys only."]}'
        )
        state: AgentState = {
            "message": "How does OAuth work?",
            "verify_pass": 1,
            "final_answer": {
                "answer": "OAuth uses API keys only.",
                "confidence": 0.8,
                "citations": [{"source_name": "auth.md", "snippet": "OAuth uses tokens."}],
            },
        }

        result = verify_node(state)

        assert result["verification_needs_retry"] is False
        assert "Unsupported claim removed" in result["final_answer"]["answer"]
        assert result["final_answer"]["confidence"] < 0.8


class TestStripUnsupportedClaims:
    def test_keeps_substantive_answer_when_claim_is_a_refusal(self):
        answer = (
            "Deploy Alliance Access 7.2.4 before raising MAX_CHANNELS.\n"
            "Set MAX_CHANNELS=80, RETRY_IDEMPOTENCY=true, and ACK_WAIT_SECONDS=45."
        )
        claim = (
            "I don't have enough information in the knowledge base to answer this question. "
            "Please try rephrasing your question or contact support for further assistance."
        )
        result = _strip_unsupported_claims(answer, [claim])
        assert result == answer
        assert "Unsupported claim removed" not in result

    def test_leaves_answer_unchanged_when_claim_is_absent(self):
        answer = "Deploy 7.2.4 first.\nThen set MAX_CHANNELS=80."
        result = _strip_unsupported_claims(answer, ["The bridge uses OAuth."])
        assert result == answer

    def test_drops_only_the_unsupported_line(self):
        answer = "Deploy 7.2.4 first.\nOAuth uses API keys only.\nSet MAX_CHANNELS=80."
        result = _strip_unsupported_claims(answer, ["OAuth uses API keys only."])
        assert "Deploy 7.2.4 first." in result
        assert "Set MAX_CHANNELS=80." in result
        assert "OAuth uses API keys only." not in result
        assert "Unsupported claim removed" not in result


class TestRouteAfterVerify:
    def test_end_on_error(self):
        state: AgentState = {"error_node": "verify"}
        assert route_after_verify(state) == "end_on_error"

    def test_retrieve_when_retry_marked(self):
        state: AgentState = {"verification_needs_retry": True}
        assert route_after_verify(state) == "retrieve"

    def test_end_when_verified(self):
        state: AgentState = {"verification_needs_retry": False}
        assert route_after_verify(state) == "end"
