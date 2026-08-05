from __future__ import annotations

from contexto_cli.main import _iter_sse_events


def test_iter_sse_events_parses_valid_data_lines():
    lines = iter(
        [
            "event: message",
            'data: {"type":"status","payload":{"message":"Retrieving"}}',
            'data: {"type":"token","payload":{"text":"Hello "}}',
            "data: not-json",
            'data: {"type":"token","payload":{"text":"world"}}',
        ]
    )
    events = list(_iter_sse_events(lines))
    assert len(events) == 3
    assert events[0]["type"] == "status"
    assert events[1]["payload"]["text"] == "Hello "
    assert events[2]["payload"]["text"] == "world"
