"""API datetimes serialize with a UTC offset so browsers do not read them as local time."""

import inspect
import types
import typing
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pydantic import BaseModel, PlainSerializer

from app.api.chat import _persistence_done_fields
from app.api.llm_status import tenant_index_metadata
from app.models import schemas
from app.models.schemas import ConnectorInstanceOut, SyncLogOut
from app.timeutil import utc_isoformat

NAIVE_UTC = datetime(2026, 12, 14, 23, 50, 2)


def _has_bare_datetime(annotation) -> bool:
    if annotation is datetime:
        return True
    origin = typing.get_origin(annotation)
    if origin is typing.Annotated:
        base, *metadata = typing.get_args(annotation)
        if base is datetime:
            return not any(isinstance(item, PlainSerializer) for item in metadata)
        return _has_bare_datetime(base)
    return any(_has_bare_datetime(arg) for arg in typing.get_args(annotation))


def _schema_models() -> list[type[BaseModel]]:
    return [
        model
        for _, model in inspect.getmembers(schemas, inspect.isclass)
        if issubclass(model, BaseModel) and model.__module__ == schemas.__name__
    ]


def test_utc_isoformat_marks_naive_values_as_utc():
    assert utc_isoformat(NAIVE_UTC) == "2026-12-14T23:50:02+00:00"


def test_utc_isoformat_converts_aware_values_to_utc():
    nzdt = timezone(timedelta(hours=13))
    assert utc_isoformat(datetime(2026, 12, 15, 12, 50, 2, tzinfo=nzdt)) == "2026-12-14T23:50:02+00:00"


@pytest.mark.parametrize("model", _schema_models(), ids=lambda m: m.__name__)
def test_schema_datetimes_use_utc_serializer(model):
    hints = typing.get_type_hints(model, include_extras=True)
    bare = [name for name, annotation in hints.items() if _has_bare_datetime(annotation)]
    assert bare == [], f"{model.__name__} fields {bare} must use UtcDatetime"


def test_connector_instance_json_carries_utc_offset():
    out = ConnectorInstanceOut(
        id=1,
        tenant_id=1,
        project_id=None,
        connector_id="github",
        display_name="repo",
        status="active",
        config={},
        last_sync_at=NAIVE_UTC,
        created_at=NAIVE_UTC,
        updated_at=NAIVE_UTC,
    )
    data = out.model_dump(mode="json")
    assert data["last_sync_at"] == "2026-12-14T23:50:02+00:00"
    assert data["created_at"].endswith("+00:00")


def test_optional_datetime_stays_null():
    out = SyncLogOut(
        id=1,
        connector_instance_id=1,
        sync_type="full",
        status="running",
        items_synced=0,
        started_at=NAIVE_UTC,
        completed_at=None,
    )
    data = out.model_dump(mode="json")
    assert data["completed_at"] is None
    assert data["started_at"] == "2026-12-14T23:50:02+00:00"


def test_chat_done_fields_carry_utc_offset():
    fields = _persistence_done_fields(
        {
            "user_message_id": 1,
            "assistant_message_id": 2,
            "user_created_at": NAIVE_UTC,
            "assistant_created_at": NAIVE_UTC,
            "session": {"id": 3, "updated_at": NAIVE_UTC},
        }
    )
    assert fields["user_created_at"] == "2026-12-14T23:50:02+00:00"
    assert fields["assistant_created_at"] == "2026-12-14T23:50:02+00:00"
    assert fields["session"]["updated_at"] == "2026-12-14T23:50:02+00:00"


def test_index_metadata_updated_at_carries_utc_offset():
    tenant = SimpleNamespace(
        index_embedding_provider="ollama",
        index_embedding_model="nomic-embed-text",
        index_updated_at=NAIVE_UTC,
    )
    db = types.SimpleNamespace(scalar=lambda _stmt: tenant)
    data = tenant_index_metadata(7, current_user={"tenant_ids": [7]}, db=db)
    assert data["index_updated_at"] == "2026-12-14T23:50:02+00:00"


def test_aware_now_round_trips_unchanged():
    now = datetime.now(UTC)
    assert utc_isoformat(now) == now.isoformat()
