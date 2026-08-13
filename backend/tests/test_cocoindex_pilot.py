"""CocoIndex dual-write shadow pilot tests."""

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest

from app.config import get_settings
from app.indexing.cocoindex_pilot import CanonicalSourceRecord, index_canonical_record


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _record(**overrides) -> CanonicalSourceRecord:
    base = dict(
        tenant_id=1,
        project_id=2,
        source_type="sharepoint_page",
        source_name="site/pages/1",
        source_url="https://example/page",
        text="incident runbook content",
        source_updated_at=datetime(2026, 8, 1, tzinfo=UTC),
        metadata={"title": "Runbook"},
    )
    base.update(overrides)
    return CanonicalSourceRecord(**base)


@patch("app.indexing.cocoindex_pilot.upsert_chunks_versioned")
def test_pilot_off_writes_main_collection_only(mock_upsert, monkeypatch):
    monkeypatch.setenv("COCOINDEX_PILOT_ENABLED", "false")
    get_settings.cache_clear()
    mock_upsert.return_value = 3

    count = index_canonical_record(_record())
    assert count == 3
    assert mock_upsert.call_count == 1
    assert mock_upsert.call_args.kwargs.get("collection_name") in (None, get_settings().qdrant_collection)


@patch("app.indexing.cocoindex_pilot.ensure_collection")
@patch("app.indexing.cocoindex_pilot.upsert_chunks_versioned")
def test_pilot_on_dual_writes_main_and_shadow(mock_upsert, mock_ensure, monkeypatch):
    monkeypatch.setenv("COCOINDEX_PILOT_ENABLED", "true")
    monkeypatch.setenv("COCOINDEX_PILOT_COLLECTION", "knowledge_chunks_cocoindex_pilot")
    get_settings.cache_clear()
    mock_upsert.return_value = 2

    with patch.dict("sys.modules", {"cocoindex": MagicMock()}):
        count = index_canonical_record(_record())

    assert count == 2
    assert mock_upsert.call_count == 2
    collections = [c.kwargs.get("collection_name") for c in mock_upsert.call_args_list]
    assert collections[0] in (None, get_settings().qdrant_collection)
    assert collections[1] == "knowledge_chunks_cocoindex_pilot"
    mock_ensure.assert_called_once()


@patch("app.indexing.cocoindex_pilot.ensure_collection")
@patch("app.indexing.cocoindex_pilot.upsert_chunks_versioned")
def test_pilot_non_strict_continues_on_shadow_failure(mock_upsert, mock_ensure, monkeypatch):
    monkeypatch.setenv("COCOINDEX_PILOT_ENABLED", "true")
    monkeypatch.setenv("COCOINDEX_PILOT_STRICT", "false")
    get_settings.cache_clear()

    def _side_effect(**kwargs):
        if kwargs.get("collection_name") == get_settings().cocoindex_pilot_collection:
            raise RuntimeError("shadow failed")
        return 4

    mock_upsert.side_effect = _side_effect

    with patch.dict("sys.modules", {"cocoindex": MagicMock()}):
        count = index_canonical_record(_record())

    assert count == 4


@patch("app.indexing.cocoindex_pilot.ensure_collection")
@patch("app.indexing.cocoindex_pilot.upsert_chunks_versioned")
def test_pilot_strict_raises_on_shadow_failure(mock_upsert, mock_ensure, monkeypatch):
    monkeypatch.setenv("COCOINDEX_PILOT_ENABLED", "true")
    monkeypatch.setenv("COCOINDEX_PILOT_STRICT", "true")
    get_settings.cache_clear()

    def _side_effect(**kwargs):
        if kwargs.get("collection_name") == get_settings().cocoindex_pilot_collection:
            raise RuntimeError("shadow failed")
        return 1

    mock_upsert.side_effect = _side_effect

    with patch.dict("sys.modules", {"cocoindex": MagicMock()}):
        with pytest.raises(RuntimeError, match="shadow failed"):
            index_canonical_record(_record())


@patch("app.indexing.cocoindex_pilot.upsert_chunks_versioned")
def test_pilot_strict_raises_when_cocoindex_missing(mock_upsert, monkeypatch):
    monkeypatch.setenv("COCOINDEX_PILOT_ENABLED", "true")
    monkeypatch.setenv("COCOINDEX_PILOT_STRICT", "true")
    get_settings.cache_clear()
    mock_upsert.return_value = 1

    real_import = __import__

    def _import(name, *args, **kwargs):
        if name == "cocoindex":
            raise ImportError("no cocoindex")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=_import):
        with pytest.raises(ImportError, match="no cocoindex"):
            index_canonical_record(_record())
