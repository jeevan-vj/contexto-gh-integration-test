"""Tests for connector syncers."""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.models.db import ConnectorInstance


@pytest.fixture
def mock_connector_instance() -> ConnectorInstance:
    inst = MagicMock(spec=ConnectorInstance)
    inst.tenant_id = 1
    inst.project_id = 0
    inst.connector_id = "slack"
    inst.config = {"channels": ["C123"]}
    inst.auth_data_encrypted = "encrypted"
    return inst


@pytest.fixture
def mock_ingest():
    with patch("app.connectors.syncers.base.ingest_text_content") as mock:
        mock.return_value = 1
        yield mock


class TestBaseSyncer:
    @pytest.mark.asyncio
    async def test_ingest_text_empty_returns_zero(self, mock_connector_instance, mock_ingest):
        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.slack import SlackSyncer

            syncer = SlackSyncer(mock_connector_instance)
            n = await syncer._ingest_text("", "source", "slack_message")
            assert n == 0
            mock_ingest.assert_not_called()

    @pytest.mark.asyncio
    async def test_ingest_text_whitespace_only_returns_zero(self, mock_connector_instance, mock_ingest):
        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.slack import SlackSyncer

            syncer = SlackSyncer(mock_connector_instance)
            n = await syncer._ingest_text("   \n  ", "source", "slack_message")
            assert n == 0
            mock_ingest.assert_not_called()

    @pytest.mark.asyncio
    async def test_ingest_if_changed_skips_unchanged_content(self, mock_connector_instance):
        class DummySyncer(BaseSyncer):
            async def sync(self) -> SyncResult:
                return SyncResult()

            async def sync_incremental(self, event_type: str, payload: dict) -> SyncResult:
                return SyncResult()

        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            with patch("app.connectors.syncers.base.get_item_hash", side_effect=[None, "hash-a"]) as mock_hash:
                with patch("app.connectors.syncers.base.compute_hash", return_value="hash-a"):
                    with patch("app.connectors.syncers.base.record_item") as mock_record:
                        with patch("app.connectors.syncers.base.touch_item") as mock_touch:
                            syncer = DummySyncer(mock_connector_instance)
                            syncer._ingest_text = AsyncMock(return_value=2)  # type: ignore[method-assign]

                            first = await syncer._ingest_if_changed(
                                source_name="demo/1",
                                source_type="jira_issue",
                                text="hello",
                            )
                            second = await syncer._ingest_if_changed(
                                source_name="demo/1",
                                source_type="jira_issue",
                                text="hello",
                            )

        assert first == 2
        assert second == 0
        assert mock_hash.call_count == 2
        mock_record.assert_called_once()
        mock_touch.assert_called_once()


class TestSlackSyncer:
    @pytest.mark.asyncio
    async def test_sync_empty_channels_returns_early(
        self, mock_connector_instance, mock_ingest
    ):
        mock_connector_instance.config = {"channels": []}
        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.slack import SlackSyncer

            syncer = SlackSyncer(mock_connector_instance)
            result = await syncer.sync()
            assert result.items_synced == 0
            assert result.errors == []

    @pytest.mark.asyncio
    async def test_sync_fetches_and_ingests(
        self, mock_connector_instance, mock_ingest
    ):
        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            with patch("app.connectors.syncers.slack.httpx.AsyncClient") as mock_client_cls:
                mock_resp1 = MagicMock()
                mock_resp1.status_code = 200
                mock_resp1.json.return_value = {"ok": True, "channel": {"name": "general"}}

                mock_resp2 = MagicMock()
                mock_resp2.status_code = 200
                mock_resp2.json.return_value = {
                    "ok": True,
                    "messages": [
                        {"type": "message", "text": "Hello world", "ts": "123.0", "user": "U1"},
                    ],
                    "response_metadata": {},
                }

                mock_replies = MagicMock()
                mock_replies.status_code = 200
                mock_replies.json.return_value = {
                    "ok": True,
                    "messages": [{"ts": "123.0", "text": "Hello world", "user": "U1"}],
                    "response_metadata": {},
                }

                mock_permalink = MagicMock()
                mock_permalink.status_code = 200
                mock_permalink.json.return_value = {
                    "ok": True,
                    "permalink": "https://acme.slack.com/archives/C123/p123",
                }

                mock_client = MagicMock()
                mock_client.get = AsyncMock(
                    side_effect=[mock_resp1, mock_resp2, mock_replies, mock_permalink]
                )

                mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=None)

                from app.connectors.syncers.slack import SlackSyncer

                syncer = SlackSyncer(mock_connector_instance)
                result = await syncer.sync()
                assert result.items_synced >= 1
                mock_ingest.assert_called()


class TestConfluenceSyncer:
    @pytest.mark.asyncio
    async def test_sync_empty_spaces_returns_early(self):
        inst = MagicMock(spec=ConnectorInstance)
        inst.tenant_id = 1
        inst.project_id = 0
        inst.config = {"spaces": []}
        inst.auth_data_encrypted = "x"

        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.confluence import ConfluenceSyncer

            syncer = ConfluenceSyncer(inst)
            result = await syncer.sync()
            assert result.items_synced == 0

    @pytest.mark.asyncio
    async def test_sync_requires_base_url(self):
        inst = MagicMock(spec=ConnectorInstance)
        inst.tenant_id = 1
        inst.project_id = 0
        inst.config = {"spaces": ["SPACE"]}
        inst.auth_data_encrypted = "x"

        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.confluence import ConfluenceSyncer

            syncer = ConfluenceSyncer(inst)
            with pytest.raises(ValueError, match="base_url"):
                await syncer.sync()


class TestJiraSyncer:
    @pytest.mark.asyncio
    async def test_sync_empty_projects_returns_early(self):
        inst = MagicMock(spec=ConnectorInstance)
        inst.tenant_id = 1
        inst.project_id = 0
        inst.config = {"projects": []}
        inst.auth_data_encrypted = "x"

        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.jira import JiraSyncer

            syncer = JiraSyncer(inst)
            result = await syncer.sync()
            assert result.items_synced == 0

    @pytest.mark.asyncio
    async def test_sync_requires_base_url(self):
        inst = MagicMock(spec=ConnectorInstance)
        inst.tenant_id = 1
        inst.project_id = 0
        inst.config = {"projects": ["PROJ"]}
        inst.auth_data_encrypted = "x"

        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.jira import JiraSyncer

            syncer = JiraSyncer(inst)
            with pytest.raises(ValueError, match="base_url"):
                await syncer.sync()

    def test_build_jql_with_cursor(self):
        inst = MagicMock(spec=ConnectorInstance)
        inst.tenant_id = 1
        inst.project_id = 0
        inst.config = {}
        inst.auth_data_encrypted = "x"
        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.jira import JiraSyncer

            syncer = JiraSyncer(inst)
            q = syncer._build_jql("CORE", datetime(2026, 1, 2, 3, 4))
            assert 'project = "CORE"' in q
            assert 'updated >=' in q
            assert "ORDER BY updated ASC" in q


class TestAzureAndSharePointSyncers:
    @pytest.mark.asyncio
    async def test_azure_sync_empty_projects_returns_early(self):
        inst = MagicMock(spec=ConnectorInstance)
        inst.tenant_id = 1
        inst.project_id = 0
        inst.id = 1
        inst.config = {"projects": []}
        inst.auth_data_encrypted = "x"
        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.azure_devops import AzureDevOpsSyncer

            syncer = AzureDevOpsSyncer(inst)
            result = await syncer.sync()
            assert result.items_synced == 0

    @pytest.mark.asyncio
    async def test_sharepoint_sync_empty_sites_returns_early(self):
        inst = MagicMock(spec=ConnectorInstance)
        inst.tenant_id = 1
        inst.project_id = 0
        inst.id = 1
        inst.sync_cursor = None
        inst.config = {"sites": []}
        inst.auth_data_encrypted = "x"
        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.sharepoint import SharePointSyncer

            syncer = SharePointSyncer(inst)
            result = await syncer.sync()
            assert result.items_synced == 0


class TestGetSyncer:
    def test_get_syncer_github(self):
        inst = MagicMock()
        inst.connector_id = "github"
        from app.connectors.syncers import get_syncer

        syncer = get_syncer(inst)
        assert syncer is not None
        assert syncer.__class__.__name__ == "GitHubSyncer"

    def test_get_syncer_slack(self):
        inst = MagicMock()
        inst.connector_id = "slack"
        from app.connectors.syncers import get_syncer

        syncer = get_syncer(inst)
        assert syncer.__class__.__name__ == "SlackSyncer"

    def test_get_syncer_azure_devops(self):
        inst = MagicMock()
        inst.connector_id = "azure_devops"
        from app.connectors.syncers import get_syncer

        syncer = get_syncer(inst)
        assert syncer.__class__.__name__ == "AzureDevOpsSyncer"

    def test_get_syncer_sharepoint(self):
        inst = MagicMock()
        inst.connector_id = "sharepoint"
        from app.connectors.syncers import get_syncer

        syncer = get_syncer(inst)
        assert syncer.__class__.__name__ == "SharePointSyncer"

    def test_get_syncer_unknown_raises(self):
        inst = MagicMock()
        inst.connector_id = "unknown_connector"
        from app.connectors.syncers import get_syncer

        with pytest.raises(ValueError, match="Unknown connector"):
            get_syncer(inst)
