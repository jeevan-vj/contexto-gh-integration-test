"""Same-incident evidence must be labeled current vs older before synthesis."""

from app.agents.synthesis import (
    _build_citations_from_ids,
    _build_evidence_with_ids,
    _build_synthesis_system_prompt,
)


def _chunk(
    chunk_id: str,
    *,
    source_name: str,
    source_type: str,
    text: str,
    updated_at: int | None = None,
    issue_key: str | None = None,
    repo: str | None = None,
    pr_number: int | None = None,
) -> dict:
    metadata: dict = {}
    if issue_key:
        metadata["issue_key"] = issue_key
    if repo:
        metadata["repo"] = repo
    if pr_number is not None:
        metadata["pr_number"] = pr_number
    payload: dict = {
        "chunk_text": text,
        "source_name": source_name,
        "source_type": source_type,
        "source_url": f"https://example.test/{chunk_id}",
        "metadata": metadata,
    }
    if updated_at is not None:
        payload["source_updated_at"] = updated_at
    return {"id": chunk_id, "score": 0.8, "payload": payload}


class TestSourceConflicts:
    def test_newer_source_is_current_and_older_source_is_stale(self):
        chunks = [
            _chunk(
                "old-slack",
                source_name="slack/incidents/HB-9104",
                source_type="slack_message",
                text="HB-9104: raise max channels to 64",
                updated_at=1_700_000_000,
            ),
            _chunk(
                "new-ticket",
                source_name="HB-9104-eom-pend-ack.md",
                source_type="jira_issue",
                text="HB-9104 still pending ack after the channel bump",
                updated_at=1_700_000_000 + 86_400,
                issue_key="HB-9104",
            ),
        ]
        evidence, lookup = _build_evidence_with_ids(chunks)
        by_id = {item["id"]: item for item in evidence}
        assert by_id["new-ticket"]["freshness"] == "current"
        assert by_id["old-slack"]["freshness"] == "older"
        assert by_id["new-ticket"]["issue_key"] == "HB-9104"
        assert by_id["old-slack"]["source_updated_at"] == 1_700_000_000

        citations = _build_citations_from_ids(["old-slack", "new-ticket"], lookup, max_citations=4)
        assert all("freshness" not in citation for citation in citations)

    def test_equal_timestamps_are_not_a_conflict(self):
        chunks = [
            _chunk(
                "a",
                source_name="runbook.md",
                source_type="document",
                text="See HB-1001",
                updated_at=1_700_000_000,
            ),
            _chunk(
                "b",
                source_name="HB-1001.md",
                source_type="jira_issue",
                text="HB-1001 opened",
                updated_at=1_700_000_000,
                issue_key="HB-1001",
            ),
        ]
        evidence, _ = _build_evidence_with_ids(chunks)
        assert all("freshness" not in item for item in evidence)

    def test_unrelated_sources_are_not_grouped(self):
        chunks = [
            _chunk(
                "a",
                source_name="payments-runbook.md",
                source_type="document",
                text="Pool size is 20",
                updated_at=1_700_000_000,
            ),
            _chunk(
                "b",
                source_name="portal-runbook.md",
                source_type="document",
                text="Session timeout is 15 minutes",
                updated_at=1_800_000_000,
            ),
        ]
        evidence, _ = _build_evidence_with_ids(chunks)
        assert all("freshness" not in item for item in evidence)

    def test_undated_sibling_is_not_called_older(self):
        chunks = [
            _chunk(
                "dated",
                source_name="HB-2201.md",
                source_type="jira_issue",
                text="HB-2201 clock skew fixed",
                updated_at=1_700_000_000,
                issue_key="HB-2201",
            ),
            _chunk(
                "undated",
                source_name="saml-runbook.md",
                source_type="document",
                text="Follow HB-2201 for clock skew",
            ),
        ]
        evidence, _ = _build_evidence_with_ids(chunks)
        by_id = {item["id"]: item for item in evidence}
        assert "freshness" not in by_id["dated"]
        assert "freshness" not in by_id["undated"]

    def test_github_ref_groups_pr_with_ticket(self):
        chunks = [
            _chunk(
                "pr",
                source_name="pr-441",
                source_type="github_pr",
                text="Raise max channels",
                updated_at=1_700_000_000 + 3_600,
                repo="harbour/payments",
                pr_number=441,
            ),
            _chunk(
                "ticket",
                source_name="ticket.md",
                source_type="jira_issue",
                text="Fixed in harbour/payments#441",
                updated_at=1_700_000_000,
                issue_key="HB-4412",
            ),
        ]
        evidence, _ = _build_evidence_with_ids(chunks)
        by_id = {item["id"]: item for item in evidence}
        assert by_id["pr"]["freshness"] == "current"
        assert by_id["ticket"]["freshness"] == "older"

    def test_prompt_tells_synthesis_not_to_merge_conflicts(self):
        prompt = _build_synthesis_system_prompt(
            grounding_instruction="",
            attachment_instruction="",
            streaming=False,
        )
        assert "freshness" in prompt
        assert "older" in prompt
        assert "Do not merge" in prompt
