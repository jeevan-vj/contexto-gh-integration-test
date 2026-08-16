"""TDD: tenant index embedding metadata (J3/E2)."""

from unittest.mock import patch

from sqlalchemy.orm import Session

from app.ingestion.common import upsert_chunks
from app.models.db import Tenant


class TestTenantIndexMetadata:
    def test_upsert_updates_tenant_index_fields(self, db_session: Session):
        tenant = Tenant(name="Index Meta Tenant")
        db_session.add(tenant)
        db_session.commit()
        db_session.refresh(tenant)

        with (
            patch_qdrant(),
            patch_embeddings(),
            patch_delete(),
            patch("app.indexing.fingerprint.SessionLocal", return_value=db_session),
            patch.object(db_session, "close"),
        ):
            upsert_chunks(
                tenant_id=tenant.id,
                project_id=1,
                source_type="document",
                source_name="doc.md",
                source_url="/doc.md",
                chunks=[{"text": "Payment gateway timeout issues.", "metadata": {}}],
            )

        db_session.refresh(tenant)
        assert tenant.index_embedding_provider is not None
        assert tenant.index_embedding_model is not None
        assert tenant.index_updated_at is not None


def patch_qdrant():
    from unittest.mock import MagicMock, patch

    mock_client = MagicMock()
    return patch("app.indexing.versioned_upsert.get_qdrant_client", return_value=mock_client)


def patch_embeddings():
    from unittest.mock import MagicMock, patch

    mock_emb = MagicMock()
    mock_emb.embed_documents.return_value = [[0.1] * 8]
    return patch("app.indexing.versioned_upsert.get_embeddings", return_value=mock_emb)


def patch_delete():
    from unittest.mock import patch

    return patch("app.indexing.versioned_upsert.delete_stale_source_revisions")
