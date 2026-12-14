"""EKR-021: the Apex runner waits for every ingest job before chat queries.

A fake Contexto server on ``httpx.MockTransport`` records requests in order. A
fake clock advances only through the injected ``sleep``, so delayed and stalled
jobs run without real waiting.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from scripts import e2e_enterprise_msp as msp

ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "data" / "apex-msp-scenario"
BASE_URL = "http://apex.test"
FAILING_UPLOAD = 5
MAX_FAKE_SECONDS = 3600.0

UploadScript = Callable[[int], tuple[int, dict | list | str]]
StatusScript = Callable[[int, int], tuple[int, dict | list | str]]


def _manifest() -> dict:
    return json.loads((SCENARIO / "manifest.json").read_text())


def _expected() -> dict:
    return json.loads((SCENARIO / "expected_queries.json").read_text())


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        if self.now > MAX_FAKE_SECONDS:
            raise AssertionError(f"runner kept polling past {MAX_FAKE_SECONDS}s of fake time")


def queued_upload(job_id: int) -> tuple[int, dict]:
    return 200, {"status": "queued", "job_id": job_id}


def sequence(*statuses: str) -> StatusScript:
    """Return each status in turn for every job, repeating the last one."""

    def script(job_id: int, read: int) -> tuple[int, dict]:
        status = statuses[min(read, len(statuses) - 1)]
        return 200, {"job_id": job_id, "status": status, "source_name": f"job-{job_id}"}

    return script


HEALTHY_STATUS = sequence("running", "completed")


class FakeContexto:
    def __init__(
        self,
        manifest: dict,
        *,
        upload: UploadScript = queued_upload,
        status: StatusScript = HEALTHY_STATUS,
    ) -> None:
        self.manifest = manifest
        self.upload = upload
        self.status = status
        self.calls: list[tuple[str, str]] = []
        self.status_reads: dict[int, int] = {}
        self.uploads = 0
        self.tenant_ids = {t["name"]: index + 1 for index, t in enumerate(manifest["tenants"])}
        self.tenant_keys = {index + 1: t["key"] for index, t in enumerate(manifest["tenants"])}

    @property
    def chat_calls(self) -> int:
        return sum(1 for method, path in self.calls if path == "/api/chat")

    @property
    def ingest_calls(self) -> int:
        return sum(1 for _, path in self.calls if path.startswith("/api/ingest/"))

    def index_of(self, predicate: Callable[[str], bool], *, last: bool = False) -> int:
        hits = [i for i, (_, path) in enumerate(self.calls) if predicate(path)]
        return hits[-1] if last else hits[0]

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if path == "/api/auth/register":
            return httpx.Response(200, json={"access_token": "test-token"})
        if path == "/api/tenants" and request.method == "GET":
            return httpx.Response(200, json=[{"id": i, "name": n} for n, i in self.tenant_ids.items()])
        projects = re.fullmatch(r"/api/tenants/(\d+)/projects(?:/(\d+))?", path)
        if projects and request.method == "GET":
            tenant_key = self.tenant_keys[int(projects.group(1))]
            rows = [
                {"id": index + 1, "name": p["name"]}
                for index, p in enumerate(self.manifest["projects"])
                if p["tenant_key"] == tenant_key
            ]
            return httpx.Response(200, json=rows)
        if projects and request.method == "PATCH":
            return httpx.Response(200, json={})
        if path in {"/api/ingest/documents", "/api/ingest/emails", "/api/ingest/source-code"}:
            self.uploads += 1
            code, body = self.upload(self.uploads)
            return _response(code, body)
        status = re.fullmatch(r"/api/ingest/status/(\d+)", path)
        if status:
            job_id = int(status.group(1))
            read = self.status_reads.get(job_id, 0)
            self.status_reads[job_id] = read + 1
            code, body = self.status(job_id, read)
            return _response(code, body)
        if path == "/api/chat":
            done = {"type": "done", "payload": {"answer": "stub answer"}}
            return httpx.Response(200, text=f"data: {json.dumps(done)}\n\n")
        return httpx.Response(404, json={"detail": f"unexpected {request.method} {path}"})


def _response(code: int, body: dict | list | str) -> httpx.Response:
    if isinstance(body, str):
        return httpx.Response(code, text=body)
    return httpx.Response(code, json=body)


def _run(server: FakeContexto, clock: FakeClock | None = None, **options) -> tuple[dict, int]:
    clock = clock or FakeClock()
    settings = {
        "skip_ingest": False,
        "skip_queries": False,
        "fast": True,
        "model_id": None,
        "job_timeout_s": 30.0,
    } | options
    with httpx.Client(transport=httpx.MockTransport(server.handler)) as client:
        return msp.run(
            client,
            base_url=BASE_URL,
            manifest=server.manifest,
            expected=_expected(),
            clock=clock,
            sleep=clock.sleep,
            **settings,
        )


class TestCompletion:
    def test_immediate_completion_counts_once_per_manifest_entry(self):
        manifest = _manifest()
        server = FakeContexto(manifest, upload=lambda job_id: (200, {"status": "completed", "job_id": job_id}))

        report, code = _run(server, skip_queries=True)

        assert code == 0
        assert server.status_reads == {}
        assert len(report["ingest"]) == len(manifest["ingest"]) == 18
        assert all(item["body"]["events"] == ["completed"] for item in report["ingest"])
        assert report["coverage"]["ok"] is True
        assert report["coverage"]["completed"] == 18

    def test_queued_running_completed_counts_once_after_polling(self):
        manifest = _manifest()
        server = FakeContexto(manifest, status=sequence("queued", "running", "completed"))
        clock = FakeClock()

        report, code = _run(server, clock, skip_queries=True)

        assert code == 0
        assert len(report["ingest"]) == 18
        assert set(server.status_reads.values()) == {3}
        for item in report["ingest"]:
            assert item["body"]["events"] == ["queued", "queued", "running", "completed"]
            assert item["body"]["status"] == "completed"
            assert item["body"]["reason"] is None
        assert clock.now > 0
        assert report["summary"]["coverage_ok"] is True

    def test_completion_no_chat_request_before_the_last_status_read(self):
        server = FakeContexto(_manifest(), status=sequence("queued", "running", "completed"))

        report, _ = _run(server)

        last_status = server.index_of(lambda p: p.startswith("/api/ingest/status/"), last=True)
        first_chat = server.index_of(lambda p: p == "/api/chat")
        assert first_chat > last_status
        assert server.chat_calls == len(_expected()["queries"])
        assert "queries_blocked" not in report or report["queries_blocked"] is None


def _fail_one_upload(body: dict | str, code: int = 200) -> UploadScript:
    def upload(job_id: int) -> tuple[int, dict]:
        return (code, body) if job_id == FAILING_UPLOAD else queued_upload(job_id)

    return upload


def _fail_one_status(code: int, status: str | None) -> StatusScript:

    def script(job_id: int, read: int) -> tuple[int, dict]:
        if job_id != FAILING_UPLOAD:
            return HEALTHY_STATUS(job_id, read)
        if status is None:
            return code, {"detail": "Forbidden"}
        return code, {"job_id": job_id, "status": status}

    return script


def _fail_one_status_body(body: list | str) -> StatusScript:
    def script(job_id: int, read: int) -> tuple[int, dict | list | str]:
        return (200, body) if job_id == FAILING_UPLOAD else HEALTHY_STATUS(job_id, read)

    return script


def _raise_on_status(error: Exception) -> StatusScript:
    def script(job_id: int, read: int) -> tuple[int, dict | list | str]:
        if job_id == FAILING_UPLOAD:
            raise error
        return HEALTHY_STATUS(job_id, read)

    return script


def _raise_on_upload(error: Exception) -> UploadScript:
    def upload(job_id: int) -> tuple[int, dict | list | str]:
        if job_id == FAILING_UPLOAD:
            raise error
        return queued_upload(job_id)

    return upload


FAILURES = {
    "failed_job": (
        {"status": _fail_one_status(200, "failed")},
        "failed",
        "job failed",
    ),
    "missing_job_id": (
        {"upload": _fail_one_upload({"status": "queued"})},
        "error",
        "pending response without job_id",
    ),
    "upload_rejected": (
        {"upload": _fail_one_upload({"detail": "boom"}, code=500)},
        "error",
        "upload HTTP 500",
    ),
    "denied_status_read": (
        {"status": _fail_one_status(403, None)},
        "denied",
        "status read HTTP 403",
    ),
    "unknown_state": (
        {"status": _fail_one_status(200, "indexing")},
        "unknown",
        "unknown job status 'indexing'",
    ),
    "status_read_not_json": (
        {"status": _fail_one_status_body("<html>proxy error</html>")},
        "unknown",
        "unreadable status body",
    ),
    "status_read_json_list": (
        {"status": _fail_one_status_body(["completed"])},
        "unknown",
        "unreadable status body",
    ),
    "status_read_network_error": (
        {"status": _raise_on_status(httpx.ConnectError("connection refused"))},
        "error",
        "status read failed: ConnectError",
    ),
    "upload_network_error": (
        {"upload": _raise_on_upload(httpx.ReadTimeout("read timed out"))},
        "error",
        "upload failed: ReadTimeout",
    ),
    "upload_not_json": (
        {"upload": _fail_one_upload("<html>gateway</html>")},
        "unknown",
        "unreadable upload body",
    ),
    "non_numeric_job_id": (
        {"upload": _fail_one_upload({"status": "queued", "job_id": "abc"})},
        "error",
        "invalid job_id 'abc'",
    ),
    "timeout": (
        {"status": _fail_one_status(200, "running")},
        "timeout",
        "timed out after 30s",
    ),
}


class TestFailures:
    @pytest.mark.parametrize("name", list(FAILURES))
    def test_failure_stops_run_with_reason_and_no_chat(self, name):
        scripts, expected_status, expected_reason = FAILURES[name]
        manifest = _manifest()
        server = FakeContexto(manifest, **scripts)
        clock = FakeClock()

        report, code = _run(server, clock)

        assert code == 1
        assert server.chat_calls == 0
        assert report["queries"] == []
        assert report["queries_blocked"]
        failing = report["ingest"][FAILING_UPLOAD - 1]
        assert failing["body"]["status"] == expected_status
        assert expected_reason in failing["body"]["reason"]
        assert report["coverage"]["ok"] is False
        incomplete = report["coverage"]["incomplete"]
        assert [entry["path"] for entry in incomplete] == [manifest["ingest"][FAILING_UPLOAD - 1]["path"]]
        assert expected_reason in incomplete[0]["reason"]
        assert len(report["ingest"]) == 18

    def test_unknown_state_stops_polling_at_once(self):
        server = FakeContexto(_manifest(), status=_fail_one_status(200, "indexing"))

        _run(server)

        assert server.status_reads[FAILING_UPLOAD] == 1

    def test_timeout_respects_the_deadline(self):
        server = FakeContexto(_manifest(), status=_fail_one_status(200, "running"))
        clock = FakeClock()

        report, _ = _run(server, clock, job_timeout_s=30.0)

        failing = report["ingest"][FAILING_UPLOAD - 1]["body"]
        assert failing["events"][-1] == "running"
        assert 30 <= server.status_reads[FAILING_UPLOAD] <= 32


class TestModes:
    def test_query_only_skips_ingestion(self):
        server = FakeContexto(_manifest())

        report, code = _run(server, skip_ingest=True)

        assert code == 1, "stub answers fail grading, so only the request counts are meaningful"
        assert report["coverage"] is None
        assert report["queries_blocked"] is None
        assert server.ingest_calls == 0
        assert report["ingest"] == []
        assert server.chat_calls == len(_expected()["queries"])

    def test_ingest_only_waits_for_completion(self):
        server = FakeContexto(_manifest(), status=sequence("queued", "running", "completed"))

        report, code = _run(server, skip_queries=True)

        assert code == 0
        assert server.chat_calls == 0
        assert set(server.status_reads.values()) == {3}
        assert report["coverage"]["ok"] is True

    def test_ingest_only_with_failed_job_returns_nonzero(self):
        server = FakeContexto(_manifest(), status=_fail_one_status(200, "failed"))

        report, code = _run(server, skip_queries=True)

        assert code == 1
        assert server.chat_calls == 0
        assert report["coverage"]["ok"] is False

    def test_skipping_both_phases_cannot_pass(self):
        server = FakeContexto(_manifest())

        _report, code = _run(server, skip_ingest=True, skip_queries=True)

        assert code == 1
        assert server.ingest_calls == 0
        assert server.chat_calls == 0


def _completed(row: dict) -> dict:
    return {
        "path": row["path"],
        "tenant_key": row["tenant_key"],
        "project_key": row["project_key"],
        "status": 200,
        "body": {"status": "completed", "reason": None},
    }


class TestCoverage:
    def test_coverage_complete_report_is_ok(self):
        rows = _manifest()["ingest"]

        coverage = msp.ingest_coverage(rows, [_completed(row) for row in rows])

        assert coverage["ok"] is True
        assert coverage["expected"] == coverage["completed"] == 18
        assert coverage["missing"] == coverage["duplicates"] == coverage["unexpected"] == []
        assert coverage["incomplete"] == []

    def test_coverage_missing_entry_fails(self):
        rows = _manifest()["ingest"]

        coverage = msp.ingest_coverage(rows, [_completed(row) for row in rows[1:]])

        assert coverage["ok"] is False
        assert coverage["missing"] == [rows[0]["path"]]

    def test_coverage_duplicate_entry_fails(self):
        rows = _manifest()["ingest"]
        results = [_completed(row) for row in rows] + [_completed(rows[2])]

        coverage = msp.ingest_coverage(rows, results)

        assert coverage["ok"] is False
        assert coverage["duplicates"] == [rows[2]["path"]]

    def test_coverage_entry_in_wrong_scope_is_unexpected_and_missing(self):
        rows = _manifest()["ingest"]
        results = [_completed(row) for row in rows]
        results[0]["project_key"] = "patient-portal"

        coverage = msp.ingest_coverage(rows, results)

        assert coverage["ok"] is False
        assert coverage["unexpected"] == [rows[0]["path"]]
        assert coverage["missing"] == [rows[0]["path"]]

    def test_coverage_incomplete_entry_fails_with_reason(self):
        rows = _manifest()["ingest"]
        results = [_completed(row) for row in rows]
        results[3]["body"] = {"status": "timeout", "reason": "timed out after 30s; last status running"}

        coverage = msp.ingest_coverage(rows, results)

        assert coverage["ok"] is False
        assert coverage["completed"] == 17
        assert coverage["incomplete"] == [
            {"path": rows[3]["path"], "status": "timeout", "reason": "timed out after 30s; last status running"}
        ]

    def test_coverage_report_matches_manifest_entries(self):
        manifest = _manifest()
        server = FakeContexto(manifest)

        report, _ = _run(server, skip_queries=True)

        keys = [(i["path"], i["tenant_key"], i["project_key"]) for i in report["ingest"]]
        expected = [(r["path"], r["tenant_key"], r["project_key"]) for r in manifest["ingest"]]
        assert keys == expected
        assert len(set(keys)) == len(keys)
