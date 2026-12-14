"""CF-5: native Jira calls share a per-site budget and honor Retry-After."""

import httpx

from app.connectors.native.atlassian import MAX_RATE_LIMIT_RETRIES
from app.connectors.native.jira import JiraConnector
from app.connectors.rate_limit import InMemoryBudgetBackend, SourceApiLimiter
from tests.connector_framework_helpers import JIRA_BASE, make_instance


class RecordingLimiter(SourceApiLimiter):
    def __init__(self) -> None:
        super().__init__(InMemoryBudgetBackend())
        self.acquired: list[str] = []
        self.paused: list[tuple[str, float]] = []

    async def acquire(self, key: str, *, per_second: int) -> None:
        self.acquired.append(key)

    async def report_retry_after(self, key: str, seconds: float) -> None:
        self.paused.append((key, seconds))


def _listing(responses: list[httpx.Response]) -> httpx.MockTransport:
    pending = iter(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        return next(pending)

    return httpx.MockTransport(handler)


async def _list_all(connector: JiraConnector) -> list[str]:
    names: list[str] = []
    async for batch in connector.list_slim_documents():
        names.extend(doc.source_name for doc in batch)
    return names


async def test_each_call_acquires_the_site_budget(db_session):
    inst = make_instance(db_session, config={"base_url": JIRA_BASE, "projects": ["ALPHA"]})
    limiter = RecordingLimiter()
    transport = _listing([httpx.Response(200, json={"issues": [{"key": "ALPHA-1"}], "isLast": True})])
    connector = JiraConnector(inst, transport=transport, limiter=limiter)

    assert await _list_all(connector) == ["ALPHA/ALPHA-1"]
    assert limiter.acquired == [f"jira:{JIRA_BASE}"]


async def test_429_reports_retry_after_and_retries(db_session):
    inst = make_instance(db_session, config={"base_url": JIRA_BASE, "projects": ["ALPHA"]})
    limiter = RecordingLimiter()
    transport = _listing(
        [
            httpx.Response(429, headers={"Retry-After": "3"}),
            httpx.Response(200, json={"issues": [{"key": "ALPHA-1"}], "isLast": True}),
        ]
    )
    connector = JiraConnector(inst, transport=transport, limiter=limiter)

    assert await _list_all(connector) == ["ALPHA/ALPHA-1"]
    assert limiter.paused == [(f"jira:{JIRA_BASE}", 3.0)]
    assert len(limiter.acquired) == 2


async def test_persistent_429_gives_up_after_retries(db_session):
    inst = make_instance(db_session, config={"base_url": JIRA_BASE, "projects": ["ALPHA"]})
    limiter = RecordingLimiter()
    transport = _listing([httpx.Response(429, headers={"Retry-After": "1"})] * (MAX_RATE_LIMIT_RETRIES + 1))
    connector = JiraConnector(inst, transport=transport, limiter=limiter)

    try:
        await _list_all(connector)
    except RuntimeError as exc:
        assert "429" in str(exc)
    else:
        raise AssertionError("expected the listing to fail")
    assert len(limiter.paused) == MAX_RATE_LIMIT_RETRIES
