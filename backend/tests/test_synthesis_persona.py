"""TDD: synthesis prompt includes persona (J1)."""

from app.agents.synthesis import _build_synthesis_prompt


class TestSynthesisPersona:
    def test_persona_in_prompt(self):
        prompt = _build_synthesis_prompt(
            question="How do refunds work?",
            evidence=[{"id": "1", "text": "30 day policy"}],
            history_section="",
            attachment_section="",
            grounding_instruction="",
            attachment_instruction="",
            persona_section="\nASSISTANT PERSONA (follow for tone, scope, and priorities):\nShopMax support tone.\n",
        )
        assert "ShopMax support tone" in prompt
        assert "technical support assistant" in prompt
