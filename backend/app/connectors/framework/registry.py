"""Maps a connector instance to its framework connector (native or legacy adapter)."""

from __future__ import annotations

from app.connectors.framework.interfaces import CheckpointedConnector, SlimConnector
from app.connectors.framework.legacy import LegacySyncerConnector
from app.connectors.native.confluence import ConfluenceConnector
from app.connectors.native.jira import JiraConnector
from app.connectors.syncers import get_syncer
from app.models.db import ConnectorInstance

NATIVE_CONNECTORS: dict[str, type[CheckpointedConnector]] = {
    "jira": JiraConnector,
    "confluence": ConfluenceConnector,
}


def supports_pruning(connector_id: str) -> bool:
    native = NATIVE_CONNECTORS.get(connector_id)
    return native is not None and issubclass(native, SlimConnector)


def build_connector(instance: ConnectorInstance) -> CheckpointedConnector:
    native = NATIVE_CONNECTORS.get(instance.connector_id)
    if native is not None:
        return native(instance)
    return LegacySyncerConnector(get_syncer(instance))
