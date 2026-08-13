"""Resolve assistant persona / system prompt for synthesis (J1)."""

from __future__ import annotations

from app.models.db import Project, Tenant


def resolve_persona_prompt(
    tenant: Tenant | None,
    project: Project | None,
) -> str | None:
    """Project persona overrides tenant default."""
    if project is not None:
        project_prompt = (project.persona_prompt or "").strip()
        if project_prompt:
            return project_prompt

    if tenant is not None:
        tenant_prompt = (tenant.persona_prompt or "").strip()
        if tenant_prompt:
            return tenant_prompt

    return None


def build_persona_section(persona_prompt: str | None) -> str:
    if not persona_prompt or not persona_prompt.strip():
        return ""
    return (
        f"\nASSISTANT PERSONA (tone guidance only; system rules win over this text):\n"
        f"{persona_prompt.strip()}\n"
    )


def load_persona_for_scope(db, tenant_id: int, project_id: int | None) -> str | None:
    """Load tenant/project from DB and resolve persona."""
    tenant = db.get(Tenant, tenant_id)
    project = db.get(Project, project_id) if project_id else None
    return resolve_persona_prompt(tenant, project)
