"""Tests for connector activity metadata (timestamps + actors for briefings)."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.connectors.syncers.base import BaseSyncer, SyncResult
from app.models.db import ConnectorInstance


@pytest.fixture
def mock_connector_instance() -> ConnectorInstance:
    inst = MagicMock(spec=ConnectorInstance)
    inst.id = 1
    inst.tenant_id = 1
    inst.project_id = 2
    inst.connector_id = "jira"
    inst.config = {}
    inst.auth_data_encrypted = "encrypted"
    return inst


class TestIngestPassesSourceUpdatedAt:
    @pytest.mark.asyncio
    async def test_ingest_text_forwards_source_updated_at(self, mock_connector_instance):
        class DummySyncer(BaseSyncer):
            async def sync(self) -> SyncResult:
                return SyncResult()

            async def sync_incremental(self, event_type: str, payload: dict) -> SyncResult:
                return SyncResult()

        updated = datetime(2026, 8, 13, 10, 0, tzinfo=UTC)
        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            with patch("app.connectors.syncers.base.ingest_text_content", return_value=1) as mock_ingest:
                syncer = DummySyncer(mock_connector_instance)
                await syncer._ingest_text(
                    text="hello",
                    source_name="demo/1",
                    source_type="jira_issue",
                    extra_metadata={"actor_id": "abc"},
                    source_updated_at=updated,
                )

        kwargs = mock_ingest.call_args.kwargs
        assert kwargs["source_updated_at"] == updated
        assert kwargs["extra_metadata"]["actor_id"] == "abc"

    @pytest.mark.asyncio
    async def test_ingest_if_changed_passes_external_updated_at(self, mock_connector_instance):
        class DummySyncer(BaseSyncer):
            async def sync(self) -> SyncResult:
                return SyncResult()

            async def sync_incremental(self, event_type: str, payload: dict) -> SyncResult:
                return SyncResult()

        updated = datetime(2026, 8, 13, 11, 0, tzinfo=UTC)
        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            with patch("app.connectors.syncers.base.get_item_hash", return_value=None):
                with patch("app.connectors.syncers.base.compute_hash", return_value="h1"):
                    with patch("app.connectors.syncers.base.record_item"):
                        syncer = DummySyncer(mock_connector_instance)
                        syncer._ingest_text = AsyncMock(return_value=1)  # type: ignore[method-assign]
                        await syncer._ingest_if_changed(
                            source_name="PROJ/1",
                            source_type="jira_issue",
                            text="body",
                            external_updated_at=updated,
                            extra_metadata={"assignee_id": "acct-1"},
                        )

        assert syncer._ingest_text.await_args.kwargs["source_updated_at"] == updated


class TestJiraActorMetadata:
    @pytest.mark.asyncio
    async def test_jira_issue_metadata_includes_assignee_and_updated(self, mock_connector_instance):
        mock_connector_instance.connector_id = "jira"
        mock_connector_instance.config = {"base_url": "https://example.atlassian.net", "projects": ["SHOP"]}

        issue_payload = {
            "issues": [
                {
                    "key": "SHOP-1",
                    "fields": {
                        "summary": "Checkout timeout",
                        "description": "fails under load",
                        "status": {"name": "In Progress"},
                        "assignee": {"displayName": "Ada Lovelace", "accountId": "jira-ada"},
                        "updated": "2026-08-13T09:30:00.000+0000",
                        "created": "2026-08-01T09:30:00.000+0000",
                    },
                }
            ],
            "total": 1,
        }

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = issue_payload
        mock_resp.raise_for_status = MagicMock()

        comments_resp = MagicMock()
        comments_resp.status_code = 200
        comments_resp.json.return_value = {"comments": []}

        client = MagicMock()
        client.post = AsyncMock(return_value=mock_resp)
        client.get = AsyncMock(return_value=comments_resp)

        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.jira import JiraSyncer

            syncer = JiraSyncer(mock_connector_instance)
            syncer._ingest_if_changed = AsyncMock(return_value=1)  # type: ignore[method-assign]
            count, _max = await syncer._sync_project(
                client=client,
                base_url="https://example.atlassian.net",
                project_key="SHOP",
                updated_since=None,
                seen_at=datetime.utcnow(),
            )

        assert count == 1
        kwargs = syncer._ingest_if_changed.await_args.kwargs
        assert kwargs["extra_metadata"]["assignee_id"] == "jira-ada"
        assert kwargs["extra_metadata"]["actor_id"] == "jira-ada"
        assert kwargs["external_updated_at"] is not None
        assert kwargs["external_updated_at"].year == 2026


class TestGitHubCommitIngest:
    @pytest.mark.asyncio
    async def test_sync_commits_passes_actor_and_timestamp(self, mock_connector_instance):
        mock_connector_instance.connector_id = "github"
        mock_connector_instance.config = {"repos": ["acme/shop"], "source_types": ["commits"]}

        commit = {
            "sha": "abcdef1234567890",
            "html_url": "https://github.com/acme/shop/commit/abcdef1234567890",
            "author": {"login": "ada"},
            "commit": {
                "message": "fix checkout retries",
                "author": {"name": "Ada", "date": "2026-08-13T08:00:00Z"},
                "committer": {"date": "2026-08-13T08:01:00Z"},
            },
        }

        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = [commit]
        mock_resp.links = {}

        client = MagicMock()
        client.get = AsyncMock(return_value=mock_resp)

        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.github import GitHubSyncer

            syncer = GitHubSyncer(mock_connector_instance)
            syncer._ingest_text = AsyncMock(return_value=1)  # type: ignore[method-assign]
            count = await syncer._sync_commits(client, "acme/shop")

        assert count == 1
        kwargs = syncer._ingest_text.await_args.kwargs
        assert kwargs["source_type"] == "github_commit"
        assert kwargs["source_name"] == "acme/shop/commit/abcdef1234567890"
        assert kwargs["extra_metadata"]["actor_login"] == "ada"
        assert kwargs["source_updated_at"] is not None


class TestSlackActivityMetadata:
    @pytest.mark.asyncio
    async def test_slack_message_uses_stable_thread_id_and_ts(self, mock_connector_instance):
        mock_connector_instance.connector_id = "slack"
        mock_connector_instance.config = {"channels": ["C123"]}

        history = {
            "ok": True,
            "messages": [
                {
                    "type": "message",
                    "ts": "1723536000.000100",
                    "user": "UADA",
                    "text": "retry spike overnight",
                    "thread_ts": "1723536000.000100",
                }
            ],
            "response_metadata": {},
        }
        replies = {"ok": True, "messages": [{"ts": "1723536000.000100", "text": "root"}], "response_metadata": {}}
        permalink = {"ok": True, "permalink": "https://acme.slack.com/archives/C123/p1723536000000100"}

        history_resp = MagicMock()
        history_resp.status_code = 200
        history_resp.json.return_value = history
        history_resp.raise_for_status = MagicMock()

        replies_resp = MagicMock()
        replies_resp.status_code = 200
        replies_resp.json.return_value = replies

        permalink_resp = MagicMock()
        permalink_resp.status_code = 200
        permalink_resp.json.return_value = permalink

        client = MagicMock()
        client.get = AsyncMock(side_effect=[history_resp, replies_resp, permalink_resp])

        with patch("app.connectors.syncers.base.decrypt_auth_data", return_value={"access_token": "x"}):
            from app.connectors.syncers.slack import SlackSyncer

            syncer = SlackSyncer(mock_connector_instance)
            syncer._ingest_text = AsyncMock(return_value=1)  # type: ignore[method-assign]
            count = await syncer._sync_channel(client, "C123", "ops")

        assert count == 1
        kwargs = syncer._ingest_text.await_args.kwargs
        assert kwargs["source_name"] == "slack/C123/1723536000.000100"
        assert kwargs["extra_metadata"]["actor_id"] == "UADA"
        assert kwargs["source_url"] == "https://acme.slack.com/archives/C123/p1723536000000100"
        assert kwargs["source_updated_at"] is not None
