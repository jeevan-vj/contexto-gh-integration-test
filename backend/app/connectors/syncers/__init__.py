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
    if instance.connector_id == "azure_devops":
        from app.connectors.syncers.azure_devops import AzureDevOpsSyncer

        return AzureDevOpsSyncer(instance)
    if instance.connector_id == "sharepoint":
        from app.connectors.syncers.sharepoint import SharePointSyncer

        return SharePointSyncer(instance)
    if instance.connector_id == "teams":
        from app.connectors.syncers.teams import TeamsSyncer

        return TeamsSyncer(instance)
    if instance.connector_id == "onenote":
        from app.connectors.syncers.onenote import OneNoteSyncer

        return OneNoteSyncer(instance)
    raise ValueError(f"Unknown connector: {instance.connector_id}")
