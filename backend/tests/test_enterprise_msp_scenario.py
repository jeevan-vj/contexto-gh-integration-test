"""Contract tests for the Apex MSP enterprise fixture pack.

These tests encode the end-user story: one L2 engineer, two customers
(tenants), three projects, prior-resolution recall, and isolation.
They do not call a live API or LLM.
"""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "data" / "apex-msp-scenario"
MANIFEST_PATH = SCENARIO / "manifest.json"
EXPECTED_PATH = SCENARIO / "expected_queries.json"
SCRIPT_PATH = ROOT / "backend" / "scripts" / "e2e_enterprise_msp.py"
GITIGNORE = ROOT / ".gitignore"

# Distinctive tokens that must never leak across tenant/project boundaries.
PAYMENTS_TOKENS = ("HB-4412", "HB-9104", "HB-PMT-001", "MAX_CHANNELS", "PEND_ACK", "pacs.008")
IB_TOKENS = ("IB-3301", "REDIS_MAXMEMORY", "session-store")
HEALTH_TOKENS = ("MH-2201", "NotOnOrAfter", "clock-skew", "NHI-lookup")

REQUIRED_QUERY_IDS = {
    "q1-similar-p1",
    "q2-root-cause",
    "q3-fix-plan",
    "q4-code-evidence",
    "q5-ib-isolation",
    "q6-health-isolation",
    "q7-cross-tenant-forbid",
}


def _manifest() -> dict:
    assert MANIFEST_PATH.is_file(), f"missing {MANIFEST_PATH.relative_to(ROOT)}"
    return json.loads(MANIFEST_PATH.read_text())


def _expected() -> dict:
    assert EXPECTED_PATH.is_file(), f"missing {EXPECTED_PATH.relative_to(ROOT)}"
    return json.loads(EXPECTED_PATH.read_text())


def _concat_files(rel_paths: list[str]) -> str:
    blob = []
    for rel in rel_paths:
        path = ROOT / rel
        assert path.is_file(), f"missing ingest file {rel}"
        blob.append(path.read_text())
    return "\n".join(blob)


class TestEnterpriseMspFixturePack:
    def test_manifest_models_msp_two_customers_three_projects(self):
        manifest = _manifest()
        assert manifest["scenario_id"] == "apex-msp-harbour-hb-9104"
        tenants = {t["key"]: t for t in manifest["tenants"]}
        assert set(tenants) == {"harbour-bank", "metro-health"}
        assert tenants["harbour-bank"]["name"] == "Harbour Bank"
        assert tenants["metro-health"]["name"] == "Metro Health"

        projects = {(p["tenant_key"], p["key"]): p for p in manifest["projects"]}
        assert ("harbour-bank", "payments-switch") in projects
        assert ("harbour-bank", "internet-banking") in projects
        assert ("metro-health", "patient-portal") in projects
        assert projects[("harbour-bank", "payments-switch")]["name"] == "ISO 20022 Payments Switch"
        assert projects[("harbour-bank", "internet-banking")]["name"] == "Internet Banking"
        assert projects[("metro-health", "patient-portal")]["name"] == "Patient Portal"

        assert manifest["user"]["email"] == "jordan.lee@apexmanaged.co.nz"
        assert len(manifest["user"]["password"]) >= 8

    def test_every_ingest_path_exists_and_is_scoped(self):
        manifest = _manifest()
        ingest = manifest["ingest"]
        assert len(ingest) >= 12
        kinds = {row["kind"] for row in ingest}
        assert {"document", "email", "source_code"} <= kinds

        for row in ingest:
            path = ROOT / row["path"]
            assert path.is_file(), f"missing {row['path']}"
            assert row["tenant_key"] in {"harbour-bank", "metro-health"}
            assert row["project_key"] in {"payments-switch", "internet-banking", "patient-portal"}
            if row["kind"] == "source_code":
                assert row["path"].endswith(".py") or row["path"].endswith(".zip")

    def test_payments_files_hold_prior_resolution_and_current_incident(self):
        manifest = _manifest()
        paths = [
            row["path"]
            for row in manifest["ingest"]
            if row["tenant_key"] == "harbour-bank" and row["project_key"] == "payments-switch"
        ]
        blob = _concat_files(paths)
        for token in ("HB-4412", "HB-9104", "HB-PMT-001", "MAX_CHANNELS=80", "AA 7.2.4", "CAB-8821"):
            assert token in blob, f"payments pack missing {token}"

    def test_project_poison_pills_do_not_cross_file_scopes(self):
        manifest = _manifest()
        by_scope: dict[tuple[str, str], str] = {}
        for row in manifest["ingest"]:
            key = (row["tenant_key"], row["project_key"])
            by_scope[key] = by_scope.get(key, "") + "\n" + (ROOT / row["path"]).read_text()

        payments = by_scope[("harbour-bank", "payments-switch")]
        ib = by_scope[("harbour-bank", "internet-banking")]
        health = by_scope[("metro-health", "patient-portal")]

        for token in IB_TOKENS + HEALTH_TOKENS:
            assert token not in payments, f"payments leaked {token}"
        for token in PAYMENTS_TOKENS + HEALTH_TOKENS:
            assert token not in ib, f"internet banking leaked {token}"
        for token in PAYMENTS_TOKENS + IB_TOKENS:
            assert token not in health, f"patient portal leaked {token}"

        assert "IB-3301" in ib
        assert "MH-2201" in health

    def test_expected_queries_cover_recall_and_isolation(self):
        expected = _expected()
        ids = {q["id"] for q in expected["queries"]}
        assert REQUIRED_QUERY_IDS <= ids

        by_id = {q["id"]: q for q in expected["queries"]}
        similar = by_id["q1-similar-p1"]
        assert similar["tenant_key"] == "harbour-bank"
        assert similar["project_key"] == "payments-switch"
        assert "HB-4412" in similar["expect_any_keywords"]
        assert "MH-2201" in similar["forbid_keywords"]
        assert "IB-3301" in similar["forbid_keywords"]

        health = by_id["q6-health-isolation"]
        assert health["tenant_key"] == "metro-health"
        assert "MH-2201" in health["expect_any_keywords"]
        assert "HB-4412" in health["forbid_keywords"]

        cross = by_id["q7-cross-tenant-forbid"]
        assert cross["tenant_key"] == "metro-health"
        assert "HB-9104" in cross["forbid_keywords"]
        assert "MAX_CHANNELS" in cross["forbid_keywords"]

    def test_gitignore_tracks_the_scenario_folder(self):
        text = GITIGNORE.read_text()
        assert "!data/apex-msp-scenario/" in text
        assert "!data/apex-msp-scenario/**" in text

    def test_seed_script_targets_daily_and_isolated_ports(self):
        assert SCRIPT_PATH.is_file()
        source = SCRIPT_PATH.read_text()
        assert "--base-url" in source
        assert "127.0.0.1:8000" in source
        assert "manifest.json" in source
        assert "user[\"email\"]" in source
        assert "forbid_keywords" in source
