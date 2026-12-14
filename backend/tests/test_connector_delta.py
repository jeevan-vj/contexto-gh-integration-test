"""Tests for connector delta state helpers."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import patch

from sqlalchemy.orm import Session, sessionmaker

from app.connectors.crypto import encrypt_auth_data
from app.connectors.delta import (
    get_cursor,
    get_item_hash,
    get_scoped_sync_state,
    list_unseen,
    purge_item,
    record_item,
    save_cursor,
    save_scoped_sync_state,
    touch_item,
)
from app.models.db import ConnectorInstance


def test_scoped_sync_state_round_trip(test_engine, db_session: Session):
    inst = ConnectorInstance(
        tenant_id=1,
        connector_id="jira",
        display_name="Jira",
        status="active",
        auth_data_encrypted=encrypt_auth_data({"access_token": "x"}),
        config_json="{}",
    )
    db_session.add(inst)
    db_session.commit()

    TestingSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    alpha = datetime(2026, 11, 1, 9, 0, 0)
    beta = datetime(2026, 11, 2, 9, 0, 0)
    full = datetime(2026, 11, 3, 9, 0, 0)
    with patch("app.connectors.delta.SessionLocal", TestingSessionLocal):
        save_scoped_sync_state(
            inst.id,
            scope_cursors={"ALPHA": alpha, "BETA": beta},
            last_full_snapshot_at=full,
        )

    db_session.refresh(inst)
    state = get_scoped_sync_state(inst)
    assert state.scope_cursors == {"ALPHA": alpha, "BETA": beta}
    assert state.last_full_snapshot_at == full
    assert get_cursor(inst) == beta


def test_scoped_sync_state_ignores_legacy_cursor():
    inst = ConnectorInstance(sync_cursor='{"last_synced_at": "2026-11-01T09:00:00+00:00"}')
    state = get_scoped_sync_state(inst)
    assert state.scope_cursors == {}
    assert state.last_full_snapshot_at is None


def test_list_unseen_filters_by_literal_prefix(test_engine, db_session: Session):
    inst = ConnectorInstance(
        tenant_id=1,
        connector_id="jira",
        display_name="Jira",
        status="active",
        auth_data_encrypted=encrypt_auth_data({"access_token": "x"}),
        config_json="{}",
    )
    db_session.add(inst)
    db_session.commit()

    TestingSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    seen_at = datetime.utcnow()
    with patch("app.connectors.delta.SessionLocal", TestingSessionLocal):
        for name in ("A_B/1", "AXB/1", "A_B2/1"):
            record_item(
                connector_instance_id=inst.id,
                source_name=name,
                source_type="jira_issue",
                content_hash="h",
                seen_at=seen_at,
            )
        unseen = list_unseen(
            connector_instance_id=inst.id,
            run_started_at=seen_at + timedelta(seconds=1),
            source_type="jira_issue",
            source_name_prefix="A_B/",
        )

    assert [item.source_name for item in unseen] == ["A_B/1"]


def test_cursor_round_trip(test_engine, db_session: Session):
    enc = encrypt_auth_data({"access_token": "x"})
    inst = ConnectorInstance(
        tenant_id=1,
        connector_id="jira",
        display_name="Jira",
        status="active",
        auth_data_encrypted=enc,
        config_json="{}",
    )
    db_session.add(inst)
    db_session.commit()
    db_session.refresh(inst)

    TestingSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    target = datetime(2026, 7, 13, 10, 0, 0)
    with patch("app.connectors.delta.SessionLocal", TestingSessionLocal):
        save_cursor(inst.id, target)

    db_session.refresh(inst)
    parsed = get_cursor(inst)
    assert parsed is not None
    assert parsed.year == 2026
    assert parsed.month == 7
    assert parsed.day == 13


def test_record_touch_and_purge_item(test_engine, db_session: Session):
    enc = encrypt_auth_data({"access_token": "x"})
    inst = ConnectorInstance(
        tenant_id=1,
        connector_id="confluence",
        display_name="Confluence",
        status="active",
        auth_data_encrypted=enc,
        config_json="{}",
    )
    db_session.add(inst)
    db_session.commit()
    db_session.refresh(inst)

    TestingSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    seen_at = datetime.utcnow()
    with patch("app.connectors.delta.SessionLocal", TestingSessionLocal):
        record_item(
            connector_instance_id=inst.id,
            source_name="SPACE/123",
            source_type="confluence_page",
            content_hash="hash-1",
            seen_at=seen_at,
        )
        assert (
            get_item_hash(
                connector_instance_id=inst.id,
                source_name="SPACE/123",
                source_type="confluence_page",
            )
            == "hash-1"
        )

        unseen = list_unseen(
            connector_instance_id=inst.id,
            run_started_at=seen_at + timedelta(seconds=1),
            source_type="confluence_page",
        )
        assert len(unseen) == 1

        touch_item(
            connector_instance_id=inst.id,
            source_name="SPACE/123",
            source_type="confluence_page",
            seen_at=seen_at + timedelta(seconds=5),
        )
        unseen_after_touch = list_unseen(
            connector_instance_id=inst.id,
            run_started_at=seen_at + timedelta(seconds=1),
            source_type="confluence_page",
        )
        assert unseen_after_touch == []

        purge_item(
            connector_instance_id=inst.id,
            source_name="SPACE/123",
            source_type="confluence_page",
        )
        assert (
            get_item_hash(
                connector_instance_id=inst.id,
                source_name="SPACE/123",
                source_type="confluence_page",
            )
            is None
        )
