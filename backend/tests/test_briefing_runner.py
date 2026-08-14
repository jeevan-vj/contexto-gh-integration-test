"""Tests for citation-backed briefing generation."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from sqlalchemy.orm import Session

from app.briefings.runner import run_briefing_generation, synthesize_briefing
from app.models.db import BriefingDefinition, Project, Tenant, User, UserExternalIdentity


def test_synthesize_empty_evidence_abstains():
    out = synthesize_briefing(
        briefing_type="morning_focus",
        chunks=[],
        project_sections=[{"project_id": 1, "project_name": "ShopMax", "evidence_count": 0}],
        identity_notes=[],
    )
    assert out["confidence"] == 0.0
    assert out["citations"] == []
    assert "enough information" in out["answer"].lower() or "no evidence" in out["answer"].lower()


def test_run_briefing_generation_groups_projects_and_cites(
    db_session: Session,
    test_tenant: Tenant,
    test_project: Project,
    test_user: User,
):
    second = Project(name="Other", tenant_id=test_tenant.id)
    db_session.add(second)
    db_session.commit()
    db_session.refresh(second)

    identity = UserExternalIdentity(
        user_id=test_user.id,
        tenant_id=test_tenant.id,
        provider="github",
        external_actor_id="ada",
    )
    db_session.add(identity)

    briefing = BriefingDefinition(
        owner_user_id=test_user.id,
        tenant_id=test_tenant.id,
        name="EOD",
        briefing_type="end_of_day",
        schedule_time="17:00",
        timezone="UTC",
        enabled=True,
    )
    briefing.project_ids = [test_project.id, second.id]
    db_session.add(briefing)
    db_session.commit()
    db_session.refresh(briefing)

    chunk = {
        "id": "c1",
        "payload": {
            "tenant_id": str(test_tenant.id),
            "project_id": str(test_project.id),
            "source_type": "github_commit",
            "source_name": "acme/shop/commit/abc",
            "source_url": "https://github.com/acme/shop/commit/abc",
            "chunk_text": "fix checkout retries",
            "actor_login": "ada",
            "source_updated_at": int(datetime.now(UTC).timestamp()),
        },
    }

    with patch("app.briefings.runner.gather_project_evidence", side_effect=[[chunk], []]):
        with patch("app.briefings.runner.synthesize_briefing") as mock_synth:
            mock_synth.return_value = {
                "answer": "ShopMax\nCompleted: fix checkout [c1]",
                "confidence": 0.8,
                "citations": [
                    {
                        "source_name": "acme/shop/commit/abc",
                        "source_type": "github_commit",
                        "snippet": "fix checkout retries",
                        "source_url": "https://github.com/acme/shop/commit/abc",
                    }
                ],
                "used_general_knowledge": False,
                "project_sections": [],
                "identity_notes": [],
            }
            run = run_briefing_generation(
                db_session,
                briefing=briefing,
                window_end=datetime.now(UTC).replace(tzinfo=None),
                window_start=datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=12),
            )

    assert run.status == "completed"
    assert run.output["final_answer"]["citations"]
    assert mock_synth.call_args.kwargs["chunks"] == [chunk]

    # Idempotent for same window
    again = run_briefing_generation(
        db_session,
        briefing=briefing,
        window_end=run.window_end,
        window_start=run.window_start,
    )
    assert again.id == run.id


def test_run_briefing_without_identities_setup_message(
    db_session: Session,
    test_tenant: Tenant,
    test_project: Project,
    test_user: User,
):
    briefing = BriefingDefinition(
        owner_user_id=test_user.id,
        tenant_id=test_tenant.id,
        name="Morning",
        briefing_type="morning_focus",
        schedule_time="08:00",
        timezone="UTC",
        enabled=True,
    )
    briefing.project_ids = [test_project.id]
    db_session.add(briefing)
    db_session.commit()
    db_session.refresh(briefing)

    run = run_briefing_generation(db_session, briefing=briefing)
    assert run.status == "completed"
    assert "identities" in run.output["final_answer"]["answer"].lower()
