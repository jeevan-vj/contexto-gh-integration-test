"""CF-1: native Jira connector on the framework (EKR-004 guarantees, checkpoints, pruning)."""

from __future__ import annotations

import json
from collections.abc import Generator
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.connectors.delta import get_scoped_sync_state
from app.connectors.framework import attempts
from app.connectors.framework.fetch import run_attempt
from app.connectors.framework.prune import prune_instance
from app.connectors.native.jira import JiraConnector
from app.models.db import ConnectorInstance, ConnectorSyncError, ConnectorSyncItem, SyncLog
from tests.connector_framework_helpers import JIRA_BASE, FakeJira, make_instance

T0 = datetime(2026, 11, 1, 9, 0, 0)
T1 = datetime(2026, 11, 2, 9, 0, 0)
NOW = datetime(2026, 12, 1, 12, 0, 0)


@pytest.fixture
def env(test_engine) -> Generator[dict, None, None]:
    session_factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    ingest = MagicMock(return_value=1)
    delete_chunks = MagicMock(return_value=0)
    with (
        patch("app.connectors.delta.SessionLocal", session_factory),
        patch("app.connectors.framework.index.ingest_text_content", ingest),
        patch("app.connectors.framework.prune.delete_chunks_by_source", delete_chunks),
    ):
        yield {"ingest": ingest, "delete_chunks": delete_chunks}


def _config(projects: list[str]) -> dict:
    return {"base_url": JIRA_BASE, "projects": projects}


def _set_projects(db_session, inst: ConnectorInstance, projects: list[str]) -> None:
    inst.config = _config(projects)
    db_session.commit()


def _make_prune_due(db_session, inst: ConnectorInstance) -> None:
    inst.prune_freq_seconds = 3600
    inst.last_pruned_at = NOW - timedelta(days=2)
    db_session.commit()


async def _sync(db_session, inst: ConnectorInstance, fake: FakeJira, now: datetime, page_size: int = 50) -> SyncLog:
    db_session.refresh(inst)
    attempt = attempts.start_attempt(db_session, inst.id, now=now)
    connector = JiraConnector(inst, transport=fake.transport(), page_size=page_size)
    try:
        await run_attempt(db_session, attempt.id, connector=connector)
    except Exception:
        pass
    db_session.expire_all()
    return db_session.get(SyncLog, attempt.id)


def _content_searches(fake: FakeJira) -> list[dict]:
    return [search for search in fake.searches if search["fields"] != ["key"]]


def _slim_searches(fake: FakeJira) -> list[dict]:
    return [search for search in fake.searches if search["fields"] == ["key"]]


def _ledger(db_session, inst) -> set[str]:
    db_session.expire_all()
    rows = db_session.scalars(
        select(ConnectorSyncItem).where(ConnectorSyncItem.connector_instance_id == inst.id)
    ).all()
    return {row.source_name for row in rows}


def _cursors(db_session, inst) -> dict[str, datetime]:
    db_session.refresh(inst)
    return get_scoped_sync_state(inst).scope_cursors


def _deleted(env) -> set[str]:
    return {call.kwargs["source_name"] for call in env["delete_chunks"].call_args_list}


class TestJiraDelta:
    async def test_first_run_lists_everything_and_records_cursor(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0, "ALPHA-2": T0 - timedelta(days=1)}})

        log = await _sync(db_session, inst, fake, NOW)

        assert log.status == "completed"
        assert _content_searches(fake)[0]["since"] is None
        assert _ledger(db_session, inst) == {"ALPHA/ALPHA-1", "ALPHA/ALPHA-2"}
        assert _cursors(db_session, inst) == {"ALPHA": T0}

    async def test_delta_run_uses_project_cursor_and_keeps_unchanged_items(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0, "ALPHA-2": T0 - timedelta(days=1)}})
        await _sync(db_session, inst, fake, NOW)
        env["ingest"].reset_mock()

        fake.projects["ALPHA"]["ALPHA-2"] = T1
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert _content_searches(fake)[-1]["since"] == "2026/11/01 09:00"
        assert [call.kwargs["source_name"] for call in env["ingest"].call_args_list] == ["ALPHA/ALPHA-2"]
        assert _deleted(env) == set()
        assert _cursors(db_session, inst) == {"ALPHA": T1}

    async def test_new_project_gets_a_full_listing(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T1}, "BETA": {"BETA-1": T0}})
        await _sync(db_session, inst, fake, NOW)

        _set_projects(db_session, inst, ["ALPHA", "BETA"])
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        beta = [search for search in _content_searches(fake) if search["project"] == "BETA"]
        assert beta[0]["since"] is None
        assert "BETA/BETA-1" in _ledger(db_session, inst)


class TestJiraCheckpoints:
    async def test_pages_checkpoint_and_resume(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        issues = {f"ALPHA-{i}": T0 + timedelta(minutes=i) for i in range(1, 6)}
        fake = FakeJira({"ALPHA": issues})
        fake.fail_search_once_at = ("ALPHA", 2)

        first = await _sync(db_session, inst, fake, NOW, page_size=2)

        assert first.status == "failed"
        assert json.loads(first.checkpoint_json)["page_token"] == "tok-2"
        fake.searches.clear()

        second = await _sync(db_session, inst, fake, NOW + timedelta(hours=1), page_size=2)

        assert second.status == "completed"
        assert [s["start_at"] for s in _content_searches(fake)] == [2, 4]
        assert all(s["since"] is None for s in _content_searches(fake))
        assert len(_ledger(db_session, inst)) == 5


class TestJiraFailures:
    async def test_failed_project_keeps_cursor_and_others_advance(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA", "BETA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0}, "BETA": {"BETA-1": T0, "BETA-2": T0}})
        await _sync(db_session, inst, fake, NOW)

        fake.projects["ALPHA"]["ALPHA-1"] = T1
        fake.search_status["BETA"] = 404
        log = await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert log.status == "completed_with_errors"
        assert _cursors(db_session, inst) == {"ALPHA": T1, "BETA": T0}
        assert _ledger(db_session, inst) == {"ALPHA/ALPHA-1", "BETA/BETA-1", "BETA/BETA-2"}
        error = db_session.scalar(select(ConnectorSyncError).where(ConnectorSyncError.sync_log_id == log.id))
        assert error.entity_id == "project:BETA"

    async def test_failed_project_is_retried_from_its_own_cursor(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA", "BETA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0}, "BETA": {"BETA-1": T0}})
        await _sync(db_session, inst, fake, NOW)
        fake.search_status["BETA"] = 404
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        del fake.search_status["BETA"]
        log = await _sync(db_session, inst, fake, NOW + timedelta(hours=2))

        beta = [search for search in _content_searches(fake) if search["project"] == "BETA"]
        assert beta[-1]["since"] == "2026/11/01 09:00"
        assert log.status == "completed"
        assert attempts.entity_backfill(db_session, inst.id) == {}

    async def test_comment_failure_is_a_document_failure_that_is_retried(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0, "ALPHA-2": T1}})
        fake.comment_status["ALPHA-1"] = 500

        log = await _sync(db_session, inst, fake, NOW)

        assert log.status == "completed_with_errors"
        assert _ledger(db_session, inst) == {"ALPHA/ALPHA-2"}
        error = db_session.scalar(select(ConnectorSyncError).where(ConnectorSyncError.sync_log_id == log.id))
        assert error.source_name == "ALPHA/ALPHA-1"
        assert _cursors(db_session, inst) == {"ALPHA": T0}

    async def test_unauthorized_fails_the_attempt_permanently(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0}})
        fake.search_status["ALPHA"] = 401

        log = await _sync(db_session, inst, fake, NOW)

        db_session.refresh(inst)
        assert log.status == "failed"
        assert inst.status == "error"

    async def test_missing_base_url_fails_permanently(self, db_session, env):
        inst = make_instance(db_session, config={"projects": ["ALPHA"]})

        log = await _sync(db_session, inst, FakeJira({}), NOW)

        db_session.refresh(inst)
        assert log.status == "failed"
        assert inst.status == "error"

    async def test_no_projects_completes_without_requests(self, db_session, env):
        inst = make_instance(db_session, config=_config([]))
        fake = FakeJira({})

        log = await _sync(db_session, inst, fake, NOW)

        assert log.status == "completed"
        assert _content_searches(fake) == []


class TestJiraPruning:
    async def test_prune_removes_issue_deleted_upstream(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0, "ALPHA-2": T0, "ALPHA-3": T0}})
        await _sync(db_session, inst, fake, NOW)

        del fake.projects["ALPHA"]["ALPHA-3"]
        _make_prune_due(db_session, inst)
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert _deleted(env) == {"ALPHA/ALPHA-3"}
        assert _ledger(db_session, inst) == {"ALPHA/ALPHA-1", "ALPHA/ALPHA-2"}
        db_session.refresh(inst)
        assert inst.last_pruned_at is not None
        assert inst.last_pruned_at > NOW - timedelta(days=2)

    async def test_prune_keeps_live_issue_missed_by_the_listing(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0, "ALPHA-2": T0, "ALPHA-3": T0}})
        await _sync(db_session, inst, fake, NOW)

        fake.hidden_from_listing = {"ALPHA-2"}
        del fake.projects["ALPHA"]["ALPHA-3"]
        _make_prune_due(db_session, inst)
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert sorted(fake.issue_lookups) == ["ALPHA-2", "ALPHA-3"]
        assert _deleted(env) == {"ALPHA/ALPHA-3"}
        assert "ALPHA/ALPHA-2" in _ledger(db_session, inst)

    async def test_prune_keeps_issue_when_lookup_errors(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0, "ALPHA-2": T0}})
        await _sync(db_session, inst, fake, NOW)

        fake.hidden_from_listing = {"ALPHA-2"}
        original = fake._handle

        def flaky_lookup(request):
            if request.url.path.endswith("/issue/ALPHA-2"):
                return httpx.Response(500, json={})
            return original(request)

        connector = JiraConnector(inst, transport=httpx.MockTransport(flaky_lookup))
        outcome = await prune_instance(db_session, inst, connector)

        assert outcome.removed == 0
        assert "ALPHA/ALPHA-2" in _ledger(db_session, inst)

    async def test_prune_skips_when_a_project_listing_fails(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA", "BETA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0, "ALPHA-2": T0}, "BETA": {"BETA-1": T0}})
        await _sync(db_session, inst, fake, NOW)

        del fake.projects["ALPHA"]["ALPHA-2"]
        fake.search_status["BETA"] = 404
        _make_prune_due(db_session, inst)
        log = await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert log.status == "completed_with_errors"
        assert _slim_searches(fake) != []
        assert _deleted(env) == set()
        assert "ALPHA/ALPHA-2" in _ledger(db_session, inst)

    async def test_prune_skips_empty_listing_when_ledger_has_items(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0}})
        await _sync(db_session, inst, fake, NOW)

        fake.projects["ALPHA"] = {}
        connector = JiraConnector(inst, transport=fake.transport())
        outcome = await prune_instance(db_session, inst, connector)

        assert outcome.removed == 0
        assert outcome.skipped_reason == "empty listing with existing ledger items"
        assert _ledger(db_session, inst) == {"ALPHA/ALPHA-1"}

    async def test_removed_project_is_pruned_after_complete_listing(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA", "BETA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0}, "BETA": {"BETA-1": T0}})
        await _sync(db_session, inst, fake, NOW)

        _set_projects(db_session, inst, ["ALPHA"])
        _make_prune_due(db_session, inst)
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert _deleted(env) == {"BETA/BETA-1"}
        assert set(_cursors(db_session, inst)) == {"ALPHA"}

    async def test_prune_not_due_skips_the_listing(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0}})
        await _sync(db_session, inst, fake, NOW)
        fake.searches.clear()

        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert _slim_searches(fake) == []

    async def test_search_uses_enhanced_jql_endpoint(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {f"ALPHA-{i}": T0 for i in range(1, 4)}})

        log = await _sync(db_session, inst, fake, NOW, page_size=2)

        assert log.status == "completed"
        assert [s["start_at"] for s in _content_searches(fake)] == [0, 2]

    async def test_slim_listing_requests_keys_only(self, db_session, env):
        inst = make_instance(db_session, config=_config(["ALPHA"]))
        fake = FakeJira({"ALPHA": {"ALPHA-1": T0, "ALPHA-2": T1}})
        connector = JiraConnector(inst, transport=fake.transport())

        names = [d.source_name async for batch in connector.list_slim_documents() for d in batch]

        assert sorted(names) == ["ALPHA/ALPHA-1", "ALPHA/ALPHA-2"]
        assert all(search["fields"] == ["key"] for search in fake.searches)
        assert all(search["since"] is None for search in fake.searches)
