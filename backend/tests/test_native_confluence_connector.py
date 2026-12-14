"""CF-6: native Confluence connector on the framework (EKR-004 guarantees, checkpoints, pruning)."""

from __future__ import annotations

import json
from collections.abc import Generator
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.connectors.delta import get_scoped_sync_state
from app.connectors.framework import attempts
from app.connectors.framework.fetch import run_attempt
from app.connectors.framework.prune import prune_instance
from app.connectors.framework.registry import build_connector, supports_pruning
from app.connectors.native.confluence import ConfluenceConnector, build_cql, page_to_document
from app.connectors.rate_limit import InMemoryBudgetBackend, SourceApiLimiter
from app.connectors.syncers.confluence import ConfluenceSyncer
from app.models.db import ConnectorInstance, ConnectorSyncError, ConnectorSyncItem, SyncLog
from tests.connector_framework_helpers import CONFLUENCE_BASE, FakeConfluence, make_instance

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


def _config(spaces: list[str]) -> dict:
    return {"base_url": CONFLUENCE_BASE, "spaces": spaces}


def _instance(db_session, spaces: list[str] | None = None, *, config: dict | None = None) -> ConnectorInstance:
    return make_instance(db_session, connector_id="confluence", config=config or _config(spaces or ["ALPHA"]))


def _set_spaces(db_session, inst: ConnectorInstance, spaces: list[str]) -> None:
    inst.config = _config(spaces)
    db_session.commit()


def _make_prune_due(db_session, inst: ConnectorInstance) -> None:
    inst.prune_freq_seconds = 3600
    inst.last_pruned_at = NOW - timedelta(days=2)
    db_session.commit()


async def _sync(db_session, inst, fake: FakeConfluence, now: datetime, page_size: int = 25) -> SyncLog:
    db_session.refresh(inst)
    attempt = attempts.start_attempt(db_session, inst.id, now=now)
    connector = ConfluenceConnector(inst, transport=fake.transport(), page_size=page_size)
    try:
        await run_attempt(db_session, attempt.id, connector=connector)
    except Exception:
        pass
    db_session.expire_all()
    return db_session.get(SyncLog, attempt.id)


def _content_searches(fake: FakeConfluence) -> list[dict]:
    return [search for search in fake.searches if search["expand"] is not None]


def _slim_searches(fake: FakeConfluence) -> list[dict]:
    return [search for search in fake.searches if search["expand"] is None]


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


class TestCql:
    def test_cursor_and_window_end(self):
        cql = build_cql("CORE", datetime(2026, 1, 2, 3, 4), datetime(2026, 1, 2, 5, 6, 30))
        assert 'space = "CORE"' in cql
        assert "type = page" in cql
        assert 'lastmodified >= "2026-01-02 03:04"' in cql
        assert 'lastmodified <= "2026-01-02 05:07"' in cql
        assert cql.endswith("ORDER BY lastmodified ASC")

    def test_space_key_quotes_are_escaped(self):
        assert 'space = "A\\"B"' in build_cql('A"B', None, None)


class TestPageDocument:
    def test_converts_storage_html_and_keeps_identity(self):
        page = {
            "id": "42",
            "title": "Checkout runbook",
            "body": {"storage": {"value": "<h2>Restart</h2><p>Run <b>restart.sh</b></p>"}},
            "version": {"when": "2026-11-01T09:00:00.000Z"},
        }
        document = page_to_document(page, space_key="OPS", base_url=CONFLUENCE_BASE)
        assert document.source_name == "OPS/42"
        assert document.source_type == "confluence_page"
        assert document.text.startswith("# Checkout runbook")
        assert "restart.sh" in document.text and "<b>" not in document.text
        assert document.source_url == f"{CONFLUENCE_BASE}/pages/viewpage.action?pageId=42"
        assert document.updated_at == T0
        assert document.metadata == {"space_key": "OPS", "page_id": "42", "title": "Checkout runbook"}

    def test_empty_body_falls_back_to_title(self):
        document = page_to_document({"id": "1", "title": "Stub"}, space_key="OPS", base_url=CONFLUENCE_BASE)
        assert document.text == "# Stub\n\nStub"


class TestConfluenceDelta:
    async def test_first_run_lists_everything_and_records_cursor(self, db_session, env):
        inst = _instance(db_session)
        fake = FakeConfluence({"ALPHA": {"1": T0, "2": T0 - timedelta(days=1)}})

        log = await _sync(db_session, inst, fake, NOW)

        assert log.status == "completed"
        assert _content_searches(fake)[0]["since"] is None
        assert _ledger(db_session, inst) == {"ALPHA/1", "ALPHA/2"}
        assert _cursors(db_session, inst) == {"ALPHA": T0}

    async def test_delta_run_uses_space_cursor_and_keeps_unchanged_pages(self, db_session, env):
        inst = _instance(db_session)
        fake = FakeConfluence({"ALPHA": {"1": T0, "2": T0 - timedelta(days=1)}})
        await _sync(db_session, inst, fake, NOW)
        env["ingest"].reset_mock()

        fake.spaces["ALPHA"]["2"] = T1
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert _content_searches(fake)[-1]["since"] == "2026-11-01 09:00"
        assert [call.kwargs["source_name"] for call in env["ingest"].call_args_list] == ["ALPHA/2"]
        assert _deleted(env) == set()
        assert _cursors(db_session, inst) == {"ALPHA": T1}

    async def test_new_space_gets_a_full_listing(self, db_session, env):
        inst = _instance(db_session)
        fake = FakeConfluence({"ALPHA": {"1": T1}, "BETA": {"9": T0}})
        await _sync(db_session, inst, fake, NOW)

        _set_spaces(db_session, inst, ["ALPHA", "BETA"])
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        beta = [search for search in _content_searches(fake) if search["space"] == "BETA"]
        assert beta[0]["since"] is None
        assert "BETA/9" in _ledger(db_session, inst)

    async def test_legacy_cursor_state_is_reused(self, db_session, env):
        inst = _instance(db_session)
        inst.sync_cursor = json.dumps({"scope_cursors": {"ALPHA": T0.isoformat()}, "last_full_snapshot_at": None})
        db_session.commit()
        fake = FakeConfluence({"ALPHA": {"1": T1}})

        await _sync(db_session, inst, fake, NOW)

        assert _content_searches(fake)[0]["since"] == "2026-11-01 09:00"


class TestConfluenceCheckpoints:
    async def test_pages_checkpoint_and_resume(self, db_session, env):
        inst = _instance(db_session)
        pages = {str(i): T0 + timedelta(minutes=i) for i in range(1, 6)}
        fake = FakeConfluence({"ALPHA": pages})
        fake.fail_search_once_at = ("ALPHA", 2)

        first = await _sync(db_session, inst, fake, NOW, page_size=2)

        assert first.status == "failed"
        assert "cursor=c-2" in json.loads(first.checkpoint_json)["next_path"]
        fake.searches.clear()

        second = await _sync(db_session, inst, fake, NOW + timedelta(hours=1), page_size=2)

        assert second.status == "completed"
        assert [s["offset"] for s in _content_searches(fake)] == [2, 4]
        assert len(_ledger(db_session, inst)) == 5

    async def test_foreign_next_link_is_not_followed(self, db_session, env):
        inst = _instance(db_session)
        fake = FakeConfluence({"ALPHA": {"1": T0, "2": T0, "3": T0}})
        fake.next_link_override = "https://evil.example.com/rest/api/content/search?cursor=c-2"

        log = await _sync(db_session, inst, fake, NOW, page_size=2)

        assert log.status == "failed"
        assert set(fake.hosts) == {"example.atlassian.net"}


class TestConfluenceFailures:
    async def test_failed_space_keeps_cursor_and_others_advance(self, db_session, env):
        inst = _instance(db_session, ["ALPHA", "BETA"])
        fake = FakeConfluence({"ALPHA": {"1": T0}, "BETA": {"7": T0, "8": T0}})
        await _sync(db_session, inst, fake, NOW)

        fake.spaces["ALPHA"]["1"] = T1
        fake.search_status["BETA"] = 404
        log = await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert log.status == "completed_with_errors"
        assert _cursors(db_session, inst) == {"ALPHA": T1, "BETA": T0}
        assert _ledger(db_session, inst) == {"ALPHA/1", "BETA/7", "BETA/8"}
        error = db_session.scalar(select(ConnectorSyncError).where(ConnectorSyncError.sync_log_id == log.id))
        assert error.entity_id == "space:BETA"

    async def test_failed_space_is_retried_from_its_own_cursor(self, db_session, env):
        inst = _instance(db_session, ["ALPHA", "BETA"])
        fake = FakeConfluence({"ALPHA": {"1": T0}, "BETA": {"7": T0}})
        await _sync(db_session, inst, fake, NOW)
        fake.search_status["BETA"] = 404
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        del fake.search_status["BETA"]
        log = await _sync(db_session, inst, fake, NOW + timedelta(hours=2))

        beta = [search for search in _content_searches(fake) if search["space"] == "BETA"]
        assert beta[-1]["since"] == "2026-11-01 09:00"
        assert log.status == "completed"

    async def test_unauthorized_fails_the_attempt_permanently(self, db_session, env):
        inst = _instance(db_session)
        fake = FakeConfluence({"ALPHA": {"1": T0}})
        fake.search_status["ALPHA"] = 401

        log = await _sync(db_session, inst, fake, NOW)

        db_session.refresh(inst)
        assert log.status == "failed"
        assert inst.status == "error"

    async def test_missing_base_url_fails_permanently(self, db_session, env):
        inst = _instance(db_session, config={"spaces": ["ALPHA"]})

        log = await _sync(db_session, inst, FakeConfluence({}), NOW)

        db_session.refresh(inst)
        assert log.status == "failed"
        assert inst.status == "error"

    async def test_no_spaces_completes_without_requests(self, db_session, env):
        inst = _instance(db_session, config=_config([]))
        fake = FakeConfluence({})

        log = await _sync(db_session, inst, fake, NOW)

        assert log.status == "completed"
        assert fake.searches == []


class TestConfluencePruning:
    async def test_prune_removes_page_deleted_upstream(self, db_session, env):
        inst = _instance(db_session)
        fake = FakeConfluence({"ALPHA": {"1": T0, "2": T0, "3": T0}})
        await _sync(db_session, inst, fake, NOW)

        del fake.spaces["ALPHA"]["3"]
        _make_prune_due(db_session, inst)
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert _deleted(env) == {"ALPHA/3"}
        assert _ledger(db_session, inst) == {"ALPHA/1", "ALPHA/2"}

    async def test_prune_keeps_live_page_missed_by_the_listing(self, db_session, env):
        inst = _instance(db_session)
        fake = FakeConfluence({"ALPHA": {"1": T0, "2": T0, "3": T0}})
        await _sync(db_session, inst, fake, NOW)

        fake.hidden_from_listing = {"2"}
        del fake.spaces["ALPHA"]["3"]
        _make_prune_due(db_session, inst)
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert sorted(fake.page_lookups) == ["2", "3"]
        assert _deleted(env) == {"ALPHA/3"}
        assert "ALPHA/2" in _ledger(db_session, inst)

    async def test_prune_removes_page_moved_to_another_space(self, db_session, env):
        inst = _instance(db_session)
        fake = FakeConfluence({"ALPHA": {"1": T0, "2": T0}})
        await _sync(db_session, inst, fake, NOW)

        fake.hidden_from_listing = {"2"}
        fake.moved["2"] = "ARCHIVE"
        connector = ConfluenceConnector(inst, transport=fake.transport())
        outcome = await prune_instance(db_session, inst, connector)

        assert outcome.removed == 1
        assert _ledger(db_session, inst) == {"ALPHA/1"}

    async def test_prune_keeps_page_when_lookup_errors(self, db_session, env):
        inst = _instance(db_session)
        fake = FakeConfluence({"ALPHA": {"1": T0, "2": T0}})
        await _sync(db_session, inst, fake, NOW)

        fake.hidden_from_listing = {"2"}
        fake.lookup_status["2"] = 500
        connector = ConfluenceConnector(inst, transport=fake.transport())
        outcome = await prune_instance(db_session, inst, connector)

        assert outcome.removed == 0
        assert "ALPHA/2" in _ledger(db_session, inst)

    async def test_prune_skips_when_a_space_listing_fails(self, db_session, env):
        inst = _instance(db_session, ["ALPHA", "BETA"])
        fake = FakeConfluence({"ALPHA": {"1": T0, "2": T0}, "BETA": {"7": T0}})
        await _sync(db_session, inst, fake, NOW)

        del fake.spaces["ALPHA"]["2"]
        fake.search_status["BETA"] = 404
        _make_prune_due(db_session, inst)
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert _slim_searches(fake) != []
        assert _deleted(env) == set()

    async def test_removed_space_is_pruned_after_complete_listing(self, db_session, env):
        inst = _instance(db_session, ["ALPHA", "BETA"])
        fake = FakeConfluence({"ALPHA": {"1": T0}, "BETA": {"7": T0}})
        await _sync(db_session, inst, fake, NOW)

        _set_spaces(db_session, inst, ["ALPHA"])
        _make_prune_due(db_session, inst)
        await _sync(db_session, inst, fake, NOW + timedelta(hours=1))

        assert _deleted(env) == {"BETA/7"}
        assert set(_cursors(db_session, inst)) == {"ALPHA"}

    async def test_slim_listing_requests_ids_without_bodies(self, db_session, env):
        inst = _instance(db_session)
        fake = FakeConfluence({"ALPHA": {"1": T0, "2": T1}})
        connector = ConfluenceConnector(inst, transport=fake.transport())

        names = [d.source_name async for batch in connector.list_slim_documents() for d in batch]

        assert sorted(names) == ["ALPHA/1", "ALPHA/2"]
        assert all(search["expand"] is None and search["since"] is None for search in fake.searches)


class RecordingLimiter(SourceApiLimiter):
    def __init__(self) -> None:
        super().__init__(InMemoryBudgetBackend())
        self.acquired: list[str] = []

    async def acquire(self, key: str, *, per_second: int) -> None:
        self.acquired.append(key)


class TestConfluenceWiring:
    async def test_calls_draw_from_the_site_budget(self, db_session):
        inst = _instance(db_session)
        limiter = RecordingLimiter()
        connector = ConfluenceConnector(inst, transport=FakeConfluence({"ALPHA": {"1": T0}}).transport(), limiter=limiter)

        [d async for batch in connector.list_slim_documents() for d in batch]

        assert limiter.acquired == [f"confluence:{CONFLUENCE_BASE}"]

    def test_registry_builds_native_connector_with_pruning(self, db_session):
        inst = _instance(db_session)
        assert isinstance(build_connector(inst), ConfluenceConnector)
        assert supports_pruning("confluence")

    async def test_legacy_syncer_only_handles_webhooks(self, db_session):
        syncer = ConfluenceSyncer(_instance(db_session))
        with pytest.raises(RuntimeError, match="connector framework"):
            await syncer.sync()
        assert (await syncer.sync_incremental("page_updated", {})).items_synced == 0
