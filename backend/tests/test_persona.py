"""TDD: per-tenant / per-project persona resolution (J1)."""

from app.rag.persona import build_persona_section, resolve_persona_prompt
from app.models.db import Project, Tenant


class TestResolvePersona:
    def test_project_overrides_tenant(self):
        tenant = Tenant(name="T", persona_prompt="Tenant voice")
        project = Project(tenant_id=1, name="P", persona_prompt="Project voice")
        assert resolve_persona_prompt(tenant, project) == "Project voice"

    def test_falls_back_to_tenant(self):
        tenant = Tenant(name="T", persona_prompt="Tenant only")
        project = Project(tenant_id=1, name="P", persona_prompt=None)
        assert resolve_persona_prompt(tenant, project) == "Tenant only"

    def test_none_when_empty(self):
        tenant = Tenant(name="T", persona_prompt="  ")
        assert resolve_persona_prompt(tenant, None) is None


class TestBuildPersonaSection:
    def test_includes_persona_text(self):
        section = build_persona_section("Be concise. Use ShopMax tone.")
        assert "Be concise" in section
        assert "PERSONA" in section

    def test_empty_persona_returns_empty(self):
        assert build_persona_section(None) == ""
        assert build_persona_section("") == ""
