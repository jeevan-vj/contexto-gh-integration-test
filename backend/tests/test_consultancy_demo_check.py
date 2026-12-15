"""Pass/fail rules for the Northline consultancy verification."""

from scripts.seed_consultancy_demo import judge_consultancy_index


def _memory_index() -> dict[str, set[str]]:
    return {
        "document": {
            "rates-known-issues.md",
            "kt-session-rates-billing.md",
            "rates-notice-runbook.md",
            "NL-2208-resolved-replay-window.md",
            "slack-nl-2208.md",
        },
        "email": {"tmpo1zzjblr.eml"},
        "github_issue": {
            "jeevan-vj/northline-rates-portal/issues/1",
            "jeevan-vj/northline-rates-portal/issues/3",
        },
        "github_pr": {"jeevan-vj/northline-rates-portal/pull/2"},
        "source_code": {"src/webhook_replay.py", "src/notice_job.py"},
    }


def test_loaded_memory_passes_before_approval():
    result = judge_consultancy_index(_memory_index(), graph_resolved_by=False, expect_approval=False)

    assert result["ok"] is True
    assert result["memory"]["pass"] is True
    assert result["memory"]["missing"] == []
    assert result["approval"]["status"] == "pending"


def test_missing_known_issues_article_fails_memory():
    index = _memory_index()
    index["document"].remove("rates-known-issues.md")

    result = judge_consultancy_index(index, graph_resolved_by=False, expect_approval=False)

    assert result["ok"] is False
    assert "rates-known-issues.md" in result["memory"]["missing"]


def test_temp_email_filename_still_counts():
    result = judge_consultancy_index(_memory_index(), graph_resolved_by=False, expect_approval=False)

    assert "email" not in result["memory"]["missing"]


def test_missing_open_github_issue_fails():
    index = _memory_index()
    index["github_issue"].discard("jeevan-vj/northline-rates-portal/issues/3")

    result = judge_consultancy_index(index, graph_resolved_by=False, expect_approval=False)

    assert any("issues/3" in item for item in result["memory"]["missing"])
    assert result["ok"] is False


def test_approval_passes_when_resolution_and_graph_link_exist():
    index = _memory_index()
    index["resolved_incident"] = {"resolved_incident_2"}

    result = judge_consultancy_index(index, graph_resolved_by=True, expect_approval=True)

    assert result["ok"] is True
    assert result["approval"]["status"] == "pass"


def test_expect_approval_fails_while_the_resolution_is_absent():
    result = judge_consultancy_index(_memory_index(), graph_resolved_by=False, expect_approval=True)

    assert result["ok"] is False
    assert result["approval"]["status"] == "pending"


def test_resolution_without_graph_link_fails():
    index = _memory_index()
    index["resolved_incident"] = {"resolved_incident_2"}

    result = judge_consultancy_index(index, graph_resolved_by=False, expect_approval=False)

    assert result["ok"] is False
    assert result["approval"]["status"] == "fail"
