"""TDD: synthesis prompt includes persona (J1)."""

from app.agents.synthesis import (
    _build_synthesis_system_prompt,
    _build_synthesis_user_payload,
)
from app.rag.persona import build_persona_section


class TestSynthesisPersona:
    def test_persona_in_user_payload_not_system_policy(self):
        persona_section = build_persona_section("ShopMax support tone.")
        system = _build_synthesis_system_prompt(
            grounding_instruction="",
            attachment_instruction="",
        )
        user = _build_synthesis_user_payload(
            question="How do refunds work?",
            evidence=[{"id": "1", "text": "30 day policy"}],
            history_section="",
            attachment_section="",
            persona_section=persona_section,
        )
        assert "ShopMax support tone" in user
        assert "ShopMax support tone" not in system
        assert "technical support assistant" in system
        assert "system rules win" in persona_section.lower()
