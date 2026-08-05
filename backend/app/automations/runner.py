"""Helpers for converting connector events into automation agent inputs."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any


def _lookup_path(payload: dict[str, Any], path: str) -> Any:
    current: Any = payload
    for segment in path.split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(segment)
    return current


def event_filter_matches(event_filter: dict[str, Any], payload: dict[str, Any]) -> bool:
    """Return True when all filter key/value pairs match payload values.

    Supports dot-path lookup (example: "issue.state").
    """
    if not event_filter:
        return True
    for key, expected in event_filter.items():
        actual = _lookup_path(payload, str(key))
        if actual != expected:
            return False
    return True


def build_automation_query(event_type: str, payload: dict[str, Any]) -> tuple[str, str]:
    """Build (trigger_summary, prompt_text) for a connector event."""
    repo = str(payload.get("repository", {}).get("full_name") or "").strip()
    action = str(payload.get("action") or "unknown").strip()

    if event_type == "issues":
        issue = payload.get("issue") or {}
        issue_number = issue.get("number")
        issue_title = str(issue.get("title") or "Untitled issue").strip()
        issue_body = str(issue.get("body") or "").strip()
        issue_state = str(issue.get("state") or "open").strip()
        author = str((issue.get("user") or {}).get("login") or "unknown").strip()
        labels = [
            str(label.get("name")).strip()
            for label in (issue.get("labels") or [])
            if isinstance(label, Mapping) and label.get("name")
        ]
        label_text = ", ".join(labels) if labels else "none"
        trigger_summary = f"github/{repo}/issues/{issue_number}"
        prompt = (
            "You are handling an automated GitHub issue triage run.\n"
            f"Event: {event_type}\n"
            f"Action: {action}\n"
            f"Repository: {repo}\n"
            f"Issue Number: {issue_number}\n"
            f"Issue State: {issue_state}\n"
            f"Author: {author}\n"
            f"Labels: {label_text}\n\n"
            f"Issue Title:\n{issue_title}\n\n"
            f"Issue Body:\n{issue_body}\n"
        )
        return trigger_summary, prompt

    if event_type.startswith("jira:"):
        issue = payload.get("issue") or {}
        fields = issue.get("fields") or {}
        project = fields.get("project") or {}
        status = fields.get("status") or {}
        priority = fields.get("priority") or {}
        reporter = fields.get("reporter") or {}
        assignee = fields.get("assignee") or {}

        issue_key = str(issue.get("key") or payload.get("issueKey") or "UNKNOWN").strip()
        project_key = str(project.get("key") or "").strip()
        summary = str(fields.get("summary") or "Untitled issue").strip()
        description_raw = fields.get("description")
        description = str(description_raw).strip() if description_raw is not None else ""
        status_name = str(status.get("name") or "unknown").strip()
        priority_name = str(priority.get("name") or "unknown").strip()
        reporter_name = str(reporter.get("displayName") or reporter.get("name") or "unknown").strip()
        assignee_name = str(assignee.get("displayName") or assignee.get("name") or "unassigned").strip()

        trigger_summary = f"jira/{project_key}/{issue_key}/{event_type}"
        prompt = (
            "You are handling an automated Jira incident run.\n"
            f"Event: {event_type}\n"
            f"Action: {action}\n"
            f"Project: {project_key}\n"
            f"Issue Key: {issue_key}\n"
            f"Status: {status_name}\n"
            f"Priority: {priority_name}\n"
            f"Reporter: {reporter_name}\n"
            f"Assignee: {assignee_name}\n\n"
            f"Issue Summary:\n{summary}\n\n"
            f"Issue Description:\n{description}\n"
        )
        return trigger_summary, prompt

    trigger_summary = f"github/{repo}/{event_type}"
    compact_payload = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), default=str)
    prompt = (
        "You are handling an automated connector event triage run.\n"
        f"Event: {event_type}\n"
        f"Action: {action}\n"
        f"Repository: {repo}\n"
        f"Payload: {compact_payload}\n"
    )
    return trigger_summary, prompt

