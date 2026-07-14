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

