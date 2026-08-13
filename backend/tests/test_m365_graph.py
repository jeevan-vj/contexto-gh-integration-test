"""Microsoft Graph foundation tests."""

import pytest
import respx
from httpx import Response

from app.connectors.graph.auth import acquire_graph_token, resolve_graph_credentials
from app.connectors.graph.client import GraphClient
from app.connectors.graph.errors import GraphAuthError, GraphRateLimitError
from app.models.db import ConnectorInstance


@pytest.mark.asyncio
@respx.mock
async def test_acquire_graph_token_client_credentials():
    respx.post("https://login.microsoftonline.com/tenant/oauth2/v2.0/token").mock(
        return_value=Response(200, json={"access_token": "graph-token"})
    )
    token = await acquire_graph_token(
        credentials=resolve_graph_credentials(
            ConnectorInstance(
                tenant_id=1,
                connector_id="sharepoint",
                display_name="SP",
                status="active",
                auth_data_encrypted="e",
                config_json='{"tenant_id":"tenant","graph_auth":{"client_id":"cid","client_secret":"sec"}}',
            ),
            auth_data={"client_id": "cid", "client_secret": "sec", "tenant_id": "tenant"},
        )
    )
    assert token == "graph-token"


@pytest.mark.asyncio
@respx.mock
async def test_graph_client_maps_auth_failure():
    respx.get("https://graph.microsoft.com/v1.0/sites").mock(return_value=Response(401))
    client = GraphClient(token="bad")
    with pytest.raises(GraphAuthError):
        await client.get_json("/sites")


@pytest.mark.asyncio
@respx.mock
async def test_graph_client_retries_rate_limit():
    route = respx.get("https://graph.microsoft.com/v1.0/sites")
    route.side_effect = [
        Response(429, headers={"Retry-After": "0"}),
        Response(200, json={"value": []}),
    ]
    client = GraphClient(token="ok")
    payload = await client.get_json("/sites")
    assert payload == {"value": []}
