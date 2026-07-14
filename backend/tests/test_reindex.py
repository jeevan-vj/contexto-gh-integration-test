"""TDD: tenant re-index job (E3)."""

from unittest.mock import MagicMock, patch

from app.ingestion.reindex import list_reindex_document_sources


class TestListReindexSources:
    def test_lists_completed_document_jobs(self, db_session, test_tenant, test_project):
        from app.models.db import IngestionJob

        db_session.add(
            IngestionJob(
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                source_type="document",
                source_name="a.md",
                source_url="/uploads/a.md",
                status="completed",
            )
        )
        db_session.add(
            IngestionJob(
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                source_type="document",
                source_name="a.md",
                source_url="/uploads/a.md",
                status="completed",
            )
        )
        db_session.add(
            IngestionJob(
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                source_type="video",
                source_name="v.txt",
                status="completed",
            )
        )
        db_session.commit()

        sources = list_reindex_document_sources(db_session, test_tenant.id, test_project.id)
        assert len(sources) == 1
        assert sources[0].source_name == "a.md"
