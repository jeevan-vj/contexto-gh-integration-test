"""Label same-incident evidence as current or older before synthesis.

Recency decay changes rank. It does not stop the model from blending a stale
Slack note with a newer ticket for the same issue. This pass only marks a
conflict when two evidence items share an issue key or GitHub ref and their
source timestamps differ by at least one hour.
"""

from __future__ import annotations

from app.context_graph.models import extract_github_refs, extract_issue_keys


CONFLICT_GAP_SECONDS = 3600


def _timestamp(item: dict) -> int | None:
    raw = item.get("source_updated_at")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _keys_for_item(item: dict) -> list[str]:
    keys: list[str] = []

    def add(value: object) -> None:
        text = str(value or "").strip()
        if text and text not in keys:
            keys.append(text)

    add(item.get("issue_key"))
    blob = " ".join(
        str(item.get(field) or "")
        for field in ("source_name", "snippet")
    )
    for key in extract_issue_keys(blob):
        add(key)
    for key in extract_github_refs(blob):
        add(key)
    repo = item.get("repo")
    number = item.get("pr_number") or item.get("issue_number")
    if repo and number:
        add(f"{repo}#{number}")
    return keys


def annotate_source_conflicts(evidence: list[dict]) -> list[dict]:
    """Set freshness on items that disagree in time for the same incident.

    Undated items stay unlabeled. Equal timestamps, or a gap under one hour,
    are not a conflict. Labels stay on the evidence payload for the prompt.
    """
    groups: dict[str, list[int]] = {}
    for index, item in enumerate(evidence):
        for key in _keys_for_item(item):
            groups.setdefault(key, []).append(index)

    # index -> (freshness, issue_key, gap_seconds)
    labels: dict[int, tuple[str, str, int]] = {}
    for key, indexes in groups.items():
        stamped = [(index, ts) for index in indexes if (ts := _timestamp(evidence[index])) is not None]
        if len(stamped) < 2:
            continue
        newest = max(ts for _, ts in stamped)
        oldest = min(ts for _, ts in stamped)
        gap = newest - oldest
        if gap < CONFLICT_GAP_SECONDS:
            continue
        for index, ts in stamped:
            freshness = "current" if ts == newest else "older"
            previous = labels.get(index)
            if previous is None or gap > previous[2]:
                labels[index] = (freshness, key, gap)

    for index, (freshness, key, _gap) in labels.items():
        evidence[index]["freshness"] = freshness
        if not evidence[index].get("issue_key"):
            evidence[index]["issue_key"] = key
    return evidence
