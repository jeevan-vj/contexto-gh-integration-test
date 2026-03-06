from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.connectors.syncers.base import BaseSyncer
    from app.models.db import ConnectorInstance


def get_syncer(instance: ConnectorInstance) -> BaseSyncer:
    if instance.connector_id == "github":
        from app.connectors.syncers.github import GitHubSyncer

        return GitHubSyncer(instance)
    raise ValueError(f"Unknown connector: {instance.connector_id}")
