"""CF-3: stop signal, pause mid-run, cancel API, resume after cancel."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import update

from app.connectors.framework import attempts
from app.connectors.framework.fetch import run_attempt
from app.connectors.framework.legacy import QUEUE_SIZE, LegacySyncerConnector
from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.models.db import ConnectorInstance, SyncLog, user_tenants
from app.security.rbac import ROLE_MEMBER
from tests.connector_framework_helpers import PagedCheckpoint, PagedConnector, doc, make_instance

NOW = datetime(2026, 12, 1, 12, 0, 0)


@pytest.fixture
def ingest():
    with patch("app.connectors.framework.index.ingest_text_content", return_value=1) as mock:
        yield mock


class HookedConnector(PagedConnector):
    """Runs ``on_page(page)`` after serving each page, before its checkpoint is saved."""

    def __init__(self, pages, on_page: Callable[[int], None]) -> None:
        super().__init__(pages)
        self.on_page = on_page

    async def load_from_checkpoint(self, start, end, checkpoint: PagedCheckpoint):
        async for item in super().load_from_checkpoint(start, end, checkpoint):
            yield item
        self.on_page(checkpoint.page)


def _log(db_session, attempt_id: int) -> SyncLog:
    db_session.expire_all()
    return db_session.get(SyncLog, attempt_id)


class TestStopSignal:
    async def test_cancel_request_stops_before_next_batch_and_keeps_checkpoint(self, db_session, ingest):
        inst = make_instance(db_session)
        inst.sync_cursor = '{"old": true}'
        db_session.commit()
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.stage_pending_cursor(db_session, attempt.id, '{"new": true}')

        def on_page(page: int) -> None:
            if page == 0:
                assert attempts.request_cancel(db_session, inst.id) is not None

        connector = HookedConnector([[doc("ALPHA/1")], [doc("ALPHA/2")], [doc("ALPHA/3")]], on_page)
        status = await run_attempt(db_session, attempt.id, connector=connector, batch_size=1)

        assert status == "canceled"
        assert connector.calls == [0]
        log = _log(db_session, attempt.id)
        assert log.status == "canceled"
        assert log.completed_at is not None
        assert PagedCheckpoint.model_validate_json(log.checkpoint_json).page == 1
        assert log.items_synced == 1
        db_session.refresh(inst)
        assert inst.sync_cursor == '{"old": true}'
        assert inst.status == "active"

    async def test_resume_after_cancel_continues_from_checkpoint(self, db_session, ingest):
        inst = make_instance(db_session)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        pages = [[doc("ALPHA/1")], [doc("ALPHA/2")]]

        def cancel_once(page: int) -> None:
            if page == 0:
                attempts.request_cancel(db_session, inst.id)

        await run_attempt(db_session, attempt.id, connector=HookedConnector(pages, cancel_once), batch_size=1)

        retry = attempts.start_attempt(db_session, inst.id, now=NOW + timedelta(minutes=5))
        assert retry.checkpoint_json is not None
        assert retry.cancel_requested_at is None
        connector = PagedConnector(pages)
        status = await run_attempt(db_session, retry.id, connector=connector, batch_size=1)

        assert status == "completed"
        assert connector.calls == [1]

    async def test_pausing_the_instance_cancels_the_running_attempt(self, db_session, ingest):
        inst = make_instance(db_session)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        def pause(page: int) -> None:
            db_session.execute(
                update(ConnectorInstance).where(ConnectorInstance.id == inst.id).values(status="paused")
            )
            db_session.commit()

        status = await run_attempt(
            db_session, attempt.id, connector=HookedConnector([[doc("ALPHA/1")], [doc("ALPHA/2")]], pause), batch_size=1
        )

        assert status == "canceled"
        log = _log(db_session, attempt.id)
        assert log.status == "canceled"
        assert "paused" in log.status_message

    async def test_cancel_before_first_batch_indexes_nothing(self, db_session, ingest):
        inst = make_instance(db_session)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)
        attempts.request_cancel(db_session, inst.id)

        status = await run_attempt(db_session, attempt.id, connector=PagedConnector([[doc("ALPHA/1")]]))

        assert status == "canceled"
        ingest.assert_not_called()


class TestRequestCancel:
    def test_returns_none_when_nothing_runs(self, db_session):
        inst = make_instance(db_session)
        assert attempts.request_cancel(db_session, inst.id) is None

    def test_webhook_runs_are_not_cancelable(self, db_session):
        inst = make_instance(db_session)
        db_session.add(
            SyncLog(connector_instance_id=inst.id, sync_type="webhook", status="running", started_at=NOW)
        )
        db_session.commit()
        assert attempts.request_cancel(db_session, inst.id) is None

    def test_second_request_after_grace_period_cancels_directly(self, db_session):
        inst = make_instance(db_session)
        attempt = attempts.start_attempt(db_session, inst.id, now=NOW)

        first = attempts.request_cancel(db_session, inst.id, now=NOW)
        assert first == attempts.CancelRequest(sync_log_id=attempt.id, status="cancel_requested")
        early = attempts.request_cancel(db_session, inst.id, now=NOW + timedelta(minutes=1))
        assert early.status == "cancel_requested"
        assert _log(db_session, attempt.id).status == "running"

        forced = attempts.request_cancel(db_session, inst.id, now=NOW + attempts.CANCEL_FORCE_AFTER)
        assert forced == attempts.CancelRequest(sync_log_id=attempt.id, status="canceled")
        assert _log(db_session, attempt.id).status == "canceled"


class _FloodSyncer(BaseSyncer):
    async def sync(self) -> SyncResult:
        result = SyncResult()
        for index in range(QUEUE_SIZE * 3):
            await self._document_sink(doc(f"FLOOD/{index}"))
            result.items_synced += 1
        return result

    async def sync_incremental(self, event_type, payload) -> SyncResult:
        return SyncResult()


class TestLegacyStop:
    async def test_closing_a_legacy_slice_with_a_full_queue_does_not_hang(self, db_session):
        inst = make_instance(db_session, connector_id="slack", config={"channels": ["c1"]})
        connector = LegacySyncerConnector(_FloodSyncer(inst))
        items = connector.load_from_checkpoint(None, NOW, connector.build_dummy_checkpoint())

        await items.__anext__()
        await asyncio.sleep(0.05)
        await asyncio.wait_for(items.aclose(), timeout=2)


class TestCancelEndpoint:
    @pytest.fixture
    def instance(self, db_session, test_tenant):
        return make_instance(db_session, tenant_id=test_tenant.id, project_id=None)

    def test_cancel_requests_stop_for_running_attempt(self, client, auth_headers, db_session, instance):
        attempt = attempts.start_attempt(db_session, instance.id)

        response = client.post(f"/api/connectors/instances/{instance.id}/sync/cancel", headers=auth_headers)

        assert response.status_code == 200
        assert response.json() == {"status": "cancel_requested", "sync_log_id": attempt.id}
        assert _log(db_session, attempt.id).cancel_requested_at is not None

    def test_409_when_nothing_runs(self, client, auth_headers, instance):
        response = client.post(f"/api/connectors/instances/{instance.id}/sync/cancel", headers=auth_headers)
        assert response.status_code == 409

    def test_404_for_unknown_instance(self, client, auth_headers):
        response = client.post("/api/connectors/instances/987654/sync/cancel", headers=auth_headers)
        assert response.status_code == 404

    def test_member_cannot_cancel(self, client, auth_headers, db_session, instance, test_user, test_tenant):
        attempts.start_attempt(db_session, instance.id)
        db_session.execute(
            update(user_tenants)
            .where(user_tenants.c.user_id == test_user.id, user_tenants.c.tenant_id == test_tenant.id)
            .values(role=ROLE_MEMBER)
        )
        db_session.commit()

        response = client.post(f"/api/connectors/instances/{instance.id}/sync/cancel", headers=auth_headers)
        assert response.status_code == 403

    def test_other_tenant_instance_is_forbidden(self, client, auth_headers, db_session, other_tenant):
        foreign = make_instance(db_session, tenant_id=other_tenant.id, project_id=None)
        attempts.start_attempt(db_session, foreign.id)

        response = client.post(f"/api/connectors/instances/{foreign.id}/sync/cancel", headers=auth_headers)
        assert response.status_code == 403
        db_session.expire_all()
        running = db_session.query(SyncLog).filter_by(connector_instance_id=foreign.id).one()
        assert running.cancel_requested_at is None
        assert running.started_at <= datetime.now(UTC).replace(tzinfo=None)
