from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class OAuthConfig:
    authorize_url: str
    token_url: str
    scopes: list[str]


@dataclass(frozen=True)
class ConnectorDef:
    id: str
    name: str
    description: str
    icon: str
    category: str
    auth_type: str  # "oauth2" | "api_key" | "token"
    supported_sources: list[str]
    is_featured: bool = False
    implemented: bool = True  # False = "Coming soon", Connect disabled
    oauth_config: OAuthConfig | None = None


CONNECTOR_REGISTRY: dict[str, ConnectorDef] = {
    "github": ConnectorDef(
        id="github",
        name="GitHub",
        description="Sync repositories, issues, PRs, wiki, and discussions",
        icon="github",
        category="developer",
        auth_type="oauth2",
        oauth_config=OAuthConfig(
            authorize_url="https://github.com/login/oauth/authorize",
            token_url="https://github.com/login/oauth/access_token",
            scopes=["repo", "read:org"],
        ),
        supported_sources=["repository", "issues", "pull_requests", "commits", "wiki", "discussions", "readme"],
        is_featured=True,
        implemented=True,
    ),
    "slack": ConnectorDef(
        id="slack",
        name="Slack",
        description="Ingest messages and threads from channels",
        icon="slack",
        category="communication",
        auth_type="oauth2",
        oauth_config=OAuthConfig(
            authorize_url="https://slack.com/oauth/v2/authorize",
            token_url="https://slack.com/api/oauth.v2.access",
            scopes=["channels:history", "channels:read", "users:read"],
        ),
        supported_sources=["channels", "threads"],
        is_featured=True,
        implemented=True,
    ),
    "jira": ConnectorDef(
        id="jira",
        name="Jira",
        description="Sync issues, epics, and project boards",
        icon="jira",
        category="project_mgmt",
        auth_type="oauth2",
        oauth_config=OAuthConfig(
            authorize_url="https://auth.atlassian.com/authorize",
            token_url="https://auth.atlassian.com/oauth/token",
            scopes=["read:jira-work", "read:jira-user"],
        ),
        supported_sources=["issues", "epics", "boards"],
        is_featured=True,
        implemented=True,
    ),
    "confluence": ConnectorDef(
        id="confluence",
        name="Confluence",
        description="Ingest pages and spaces from Confluence",
        icon="confluence",
        category="docs",
        auth_type="oauth2",
        oauth_config=OAuthConfig(
            authorize_url="https://auth.atlassian.com/authorize",
            token_url="https://auth.atlassian.com/oauth/token",
            scopes=["read:confluence-content.all", "read:confluence-space.summary"],
        ),
        supported_sources=["pages", "spaces"],
        is_featured=True,
        implemented=True,
    ),
    "azure_devops": ConnectorDef(
        id="azure_devops",
        name="Azure DevOps",
        description="Sync work items, wiki pages, and repositories",
        icon="azure_devops",
        category="developer",
        auth_type="token",
        supported_sources=["work_items", "wiki", "repos"],
        is_featured=True,
        implemented=True,
    ),
    "sharepoint": ConnectorDef(
        id="sharepoint",
        name="SharePoint",
        description="Ingest SharePoint document libraries and modern pages via Microsoft Graph",
        icon="sharepoint",
        category="docs",
        auth_type="api_key",
        supported_sources=["documents", "pages"],
        is_featured=True,
        implemented=True,
    ),
    "teams": ConnectorDef(
        id="teams",
        name="Microsoft Teams",
        description="Index selected standard channel threads for incident memory",
        icon="teams",
        category="communication",
        auth_type="oauth2",
        oauth_config=OAuthConfig(
            authorize_url="https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
            token_url="https://login.microsoftonline.com/common/oauth2/v2.0/token",
            scopes=[
                "ChannelMessage.Read.All",
                "Team.ReadBasic.All",
                "Channel.ReadBasic.All",
                "offline_access",
            ],
        ),
        supported_sources=["teams_threads"],
        is_featured=True,
        implemented=True,
    ),
    "onenote": ConnectorDef(
        id="onenote",
        name="OneNote",
        description="Poll OneNote notebook sections and index page content",
        icon="onenote",
        category="docs",
        auth_type="oauth2",
        oauth_config=OAuthConfig(
            authorize_url="https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
            token_url="https://login.microsoftonline.com/common/oauth2/v2.0/token",
            scopes=["Notes.Read", "offline_access"],
        ),
        supported_sources=["onenote_pages"],
        is_featured=False,
        implemented=True,
    ),
    "notion": ConnectorDef(
        id="notion",
        name="Notion",
        description="Sync pages and databases from Notion",
        icon="notion",
        category="docs",
        auth_type="oauth2",
        supported_sources=["pages", "databases"],
        is_featured=False,
        implemented=False,
    ),
    "google_drive": ConnectorDef(
        id="google_drive",
        name="Google Drive",
        description="Ingest documents, sheets, and slides",
        icon="google_drive",
        category="docs",
        auth_type="oauth2",
        supported_sources=["documents", "spreadsheets", "presentations"],
        is_featured=False,
        implemented=False,
    ),
}


def get_connector_def(connector_id: str) -> ConnectorDef | None:
    return CONNECTOR_REGISTRY.get(connector_id)


def list_connectors(category: str | None = None, search: str | None = None) -> list[ConnectorDef]:
    result = list(CONNECTOR_REGISTRY.values())
    if category:
        result = [c for c in result if c.category == category]
    if search:
        q = search.lower()
        result = [c for c in result if q in c.name.lower() or q in c.description.lower()]
    return result
