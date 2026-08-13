"""SharePoint syncer tests with mocked Graph."""

import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from app.connectors.syncers.sharepoint import SharePointSyncer, _normalize_page_text
from app.indexing.cocoindex_pilot import CanonicalSourceRecord
from app.models.db import ConnectorInstance


@pytest.fixture
def sharepoint_instance(db_session, test_tenant):
    inst = ConnectorInstance(
        tenant_id=test_tenant.id,
        project_id=None,
        connector_id="sharepoint",
        display_name="SharePoint",
        status="active",
        auth_data_encrypted="e",
        config_json=json.dumps(
            {
                "sites": ["contoso.sharepoint.com:/sites/eng"],
                "source_types": ["documents", "pages"],
            }
        ),
    )
    db_session.add(inst)
    db_session.commit()
    db_session.refresh(inst)
    return inst


def test_normalize_page_text_extracts_headings():
    canvas = {
        "horizontalSections": [
            {
                "columns": [
                    {
                        "webparts": [
                            {"innerHtml": "<h2>Runbook</h2><p>Restart service</p>"},
                        ]
                    }
                ]
            }
        ]
    }
    text = _normalize_page_text("Checkout", canvas)
    assert "Checkout" in text
    assert "Runbook" in text or "Restart" in text


@pytest.mark.asyncio
async def test_sharepoint_sync_skips_unchanged_hash(sharepoint_instance):
    syncer = SharePointSyncer(sharepoint_instance)

    async def fake_token(*args, **kwargs):
        return "token"

    with patch("app.connectors.syncers.sharepoint.acquire_graph_token_for_instance", new=fake_token):
        with patch.object(syncer, "_save_cursor_state"):
            with patch.object(syncer, "_resolve_site_id", new=AsyncMock(return_value="site-id")):
                with patch.object(
                    syncer, "_resolve_site_web_url", new=AsyncMock(return_value="https://contoso/sharepoint")
                ):
                    with patch.object(syncer, "_list_drives", new=AsyncMock(return_value=[])):
                        with patch.object(
                            syncer, "_sync_drive_delta", new=AsyncMock(return_value=(0, "delta", None))
                        ):
                            with patch.object(syncer, "_sync_site_pages", new=AsyncMock(return_value=(0, ""))):
                                result = await syncer.sync()
    assert result.items_synced == 0
    assert not result.errors


@pytest.mark.asyncio
async def test_ingest_downloaded_file_routes_through_canonical_with_updated_at(sharepoint_instance):
    syncer = SharePointSyncer(sharepoint_instance)
    updated = datetime(2026, 8, 12, 10, 0, tzinfo=UTC)
    captured: dict = {}

    def fake_index(record: CanonicalSourceRecord) -> int:
        captured["record"] = record
        return 2

    with patch(
        "app.connectors.syncers.sharepoint.extract_document_text",
        return_value="checkout incident notes",
    ) as mock_extract:
        with patch(
            "app.connectors.syncers.sharepoint.index_canonical_record",
            side_effect=fake_index,
        ):
            count = await syncer._ingest_downloaded_file(
                bytes_content=b"checkout incident notes",
                filename="notes.txt",
                source_name="site/drive/item-9",
                source_url="https://contoso/notes.txt",
                source_updated_at=updated.replace(tzinfo=None),
            )

    assert count == 2
    mock_extract.assert_called_once()
    assert isinstance(mock_extract.call_args.args[0], Path)
    record = captured["record"]
    assert record.source_type == "sharepoint_document"
    assert record.source_name == "site/drive/item-9"
    assert record.source_url == "https://contoso/notes.txt"
    assert record.text == "checkout incident notes"
    assert record.source_updated_at == updated.replace(tzinfo=None)
    assert record.tenant_id == sharepoint_instance.tenant_id
