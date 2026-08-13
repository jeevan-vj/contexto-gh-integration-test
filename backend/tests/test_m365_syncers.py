"""Teams and OneNote syncer smoke tests."""

import json
from unittest.mock import AsyncMock, patch

import pytest

from app.connectors.syncers.onenote import OneNoteSyncer, _normalize_page_html
from app.connectors.syncers.teams import TeamsSyncer, _normalize_thread_text
from app.models.db import ConnectorInstance


@pytest.mark.asyncio
async def test_teams_distill_thread_includes_resolution():
    root = {"body": {"content": "Why are retries spiking?"}}
    replies = [{"from": {"user": {"displayName": "Alex"}}, "body": {"content": "Increase pool size."}}]
    text = _normalize_thread_text(root, replies)
    assert "Question:" in text
    assert "Resolution:" in text


def test_onenote_normalize_page_html():
    page = {"title": "Runbook"}
    text = _normalize_page_html(page, "<p>Restart service</p>")
    assert text.startswith("# Runbook")


@pytest.mark.asyncio
async def test_onenote_sync_requires_sections(db_session, test_tenant):
    inst = ConnectorInstance(
        tenant_id=test_tenant.id,
        connector_id="onenote",
        display_name="OneNote",
        status="active",
        auth_data_encrypted="e",
        config_json="{}",
    )
    db_session.add(inst)
    db_session.commit()
    syncer = OneNoteSyncer(inst)
    result = await syncer.sync()
    assert result.items_synced == 0


@pytest.mark.asyncio
async def test_teams_sync_requires_channels(db_session, test_tenant):
    inst = ConnectorInstance(
        tenant_id=test_tenant.id,
        connector_id="teams",
        display_name="Teams",
        status="active",
        auth_data_encrypted="e",
        config_json="{}",
    )
    db_session.add(inst)
    db_session.commit()
    syncer = TeamsSyncer(inst)
    result = await syncer.sync()
    assert result.items_synced == 0
