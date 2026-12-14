"""CF-1: index stage (batched ledger, hash skip, tenant scoping, per-document failures)."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import pytest
from sqlalchemy import event, select

from app.connectors.delta import compute_hash
from app.connectors.framework.index import index_documents
from app.models.db import ConnectorSyncItem
from tests.connector_framework_helpers import doc, make_instance

SEEN = datetime(2026, 12, 1, 12, 0, 0)


def _ledger(db_session, inst) -> dict[str, ConnectorSyncItem]:
    db_session.expire_all()
    rows = db_session.scalars(
        select(ConnectorSyncItem).where(ConnectorSyncItem.connector_instance_id == inst.id)
    ).all()
    return {row.source_name: row for row in rows}


def _seed(db_session, inst, name: str, text: str, seen: datetime) -> None:
    db_session.add(
        ConnectorSyncItem(
            connector_instance_id=inst.id,
            source_name=name,
            source_type="jira_issue",
            content_hash=compute_hash(text),
            last_seen_at=seen,
        )
    )
    db_session.commit()


class TestIndexDocuments:
    def test_unchanged_documents_are_skipped_and_touched(self, db_session):
        inst = make_instance(db_session)
        old_seen = datetime(2026, 11, 1)
        _seed(db_session, inst, "ALPHA/1", "same", old_seen)
        document = doc("ALPHA/1", "same").model_copy(update={"seen_at": SEEN})

        with patch("app.connectors.framework.index.ingest_text_content", return_value=1) as ingest:
            outcome = index_documents(db_session, inst, [document])

        ingest.assert_not_called()
        assert outcome.indexed == 0
        assert outcome.skipped == 1
        assert _ledger(db_session, inst)["ALPHA/1"].last_seen_at == SEEN

    def test_changed_documents_are_ingested_with_instance_scope(self, db_session):
        inst = make_instance(db_session, tenant_id=42, project_id=9)
        _seed(db_session, inst, "ALPHA/1", "old", datetime(2026, 11, 1))
        document = doc("ALPHA/1", "new").model_copy(
            update={"source_url": "https://x/ALPHA-1", "metadata": {"issue_key": "ALPHA-1"}, "seen_at": SEEN}
        )

        with patch("app.connectors.framework.index.ingest_text_content", return_value=2) as ingest:
            outcome = index_documents(db_session, inst, [document])

        kwargs = ingest.call_args.kwargs
        assert kwargs["tenant_id"] == 42
        assert kwargs["project_id"] == 9
        assert kwargs["source_name"] == "ALPHA/1"
        assert kwargs["source_url"] == "https://x/ALPHA-1"
        assert kwargs["extra_metadata"]["issue_key"] == "ALPHA-1"
        assert kwargs["extra_metadata"]["provider"] == "jira"
        assert kwargs["extra_metadata"]["connector_instance_id"] == inst.id
        assert outcome.indexed == 2
        assert _ledger(db_session, inst)["ALPHA/1"].content_hash == compute_hash("new")

    def test_project_less_instance_uses_project_zero(self, db_session):
        inst = make_instance(db_session, project_id=None)

        with patch("app.connectors.framework.index.ingest_text_content", return_value=1) as ingest:
            index_documents(db_session, inst, [doc("ALPHA/1")])

        assert ingest.call_args.kwargs["project_id"] == 0

    def test_one_ledger_query_per_batch(self, db_session, test_engine):
        inst = make_instance(db_session)
        documents = [doc(f"ALPHA/{i}") for i in range(20)]
        statements: list[str] = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT") and "connector_sync_items" in statement:
                statements.append(statement)

        event.listen(test_engine, "before_cursor_execute", capture)
        try:
            with patch("app.connectors.framework.index.ingest_text_content", return_value=1):
                index_documents(db_session, inst, documents)
        finally:
            event.remove(test_engine, "before_cursor_execute", capture)

        assert len(statements) == 1

    def test_ingest_failure_is_a_document_failure_and_keeps_old_hash(self, db_session):
        inst = make_instance(db_session)
        _seed(db_session, inst, "ALPHA/1", "old", datetime(2026, 11, 1))

        def flaky(**kwargs):
            if kwargs["source_name"] == "ALPHA/1":
                raise ValueError("embedding rejected input")
            return 1

        with patch("app.connectors.framework.index.ingest_text_content", side_effect=flaky):
            outcome = index_documents(db_session, inst, [doc("ALPHA/1", "new"), doc("ALPHA/2")])

        assert outcome.indexed == 1
        assert len(outcome.failures) == 1
        assert outcome.failures[0].source_name == "ALPHA/1"
        ledger = _ledger(db_session, inst)
        assert ledger["ALPHA/1"].content_hash == compute_hash("old")
        assert "ALPHA/2" in ledger

    def test_all_documents_failing_raises(self, db_session):
        inst = make_instance(db_session)

        with patch("app.connectors.framework.index.ingest_text_content", side_effect=ConnectionError("embeddings down")):
            with pytest.raises(ConnectionError, match="embeddings down"):
                index_documents(db_session, inst, [doc("ALPHA/1"), doc("ALPHA/2")])

        assert _ledger(db_session, inst) == {}

    def test_untracked_documents_skip_the_ledger(self, db_session):
        inst = make_instance(db_session, connector_id="slack")

        with patch("app.connectors.framework.index.ingest_text_content", return_value=1) as ingest:
            outcome = index_documents(db_session, inst, [doc("general/1", source_type="slack_message", ledger=False)])

        ingest.assert_called_once()
        assert outcome.indexed == 1
        assert _ledger(db_session, inst) == {}

    def test_empty_text_is_touched_not_ingested(self, db_session):
        inst = make_instance(db_session)
        _seed(db_session, inst, "ALPHA/1", "old", datetime(2026, 11, 1))
        document = doc("ALPHA/1", "   ").model_copy(update={"seen_at": SEEN})

        with patch("app.connectors.framework.index.ingest_text_content", return_value=1) as ingest:
            outcome = index_documents(db_session, inst, [document])

        ingest.assert_not_called()
        assert outcome.skipped == 1
        assert _ledger(db_session, inst)["ALPHA/1"].last_seen_at == SEEN

    def test_duplicate_source_names_in_one_batch_index_once(self, db_session):
        inst = make_instance(db_session)

        with patch("app.connectors.framework.index.ingest_text_content", return_value=1) as ingest:
            index_documents(db_session, inst, [doc("ALPHA/1", "v1"), doc("ALPHA/1", "v2")])

        assert ingest.call_count == 1
        assert ingest.call_args.kwargs["text"] == "v2"
        assert _ledger(db_session, inst)["ALPHA/1"].content_hash == compute_hash("v2")
