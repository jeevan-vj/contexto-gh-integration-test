from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.connectors.syncers.base import BaseSyncer
    from app.models.db import ConnectorInstance


def get_syncer(instance: ConnectorInstance) -> BaseSyncer:
    if instance.connector_id == "github":
        from app.connectors.syncers.github import GitHubSyncer

        return GitHubSyncer(instance)
    if instance.connector_id == "slack":
        from app.connectors.syncers.slack import SlackSyncer

        return SlackSyncer(instance)
    if instance.connector_id == "confluence":
        from app.connectors.syncers.confluence import ConfluenceSyncer

        return ConfluenceSyncer(instance)
    if instance.connector_id == "jira":
        from app.connectors.syncers.jira import JiraSyncer

        return JiraSyncer(instance)
    raise ValueError(f"Unknown connector: {instance.connector_id}")
