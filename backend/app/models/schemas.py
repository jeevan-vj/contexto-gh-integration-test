from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, PlainSerializer, model_validator

from app.timeutil import utc_isoformat

UtcDatetime = Annotated[datetime, PlainSerializer(utc_isoformat, return_type=str, when_used="json")]


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    tenant_name: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TenantOut(BaseModel):
    id: int
    name: str
    role: str | None = None


class ProjectOut(BaseModel):
    id: int
    tenant_id: int
    name: str
    persona_prompt: str | None = None


class CreateTenantRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class UpdateProjectRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    persona_prompt: str | None = Field(default=None, max_length=8000)


class MeResponse(BaseModel):
    id: int
    email: EmailStr
    tenants: list[TenantOut]
    tenant_roles: dict[int, str] = Field(default_factory=dict)


class OidcConfigOut(BaseModel):
    enabled: bool
    login_url: str | None = None


class OidcExchangeRequest(BaseModel):
    code: str = Field(min_length=1)


class UpdateMemberRoleRequest(BaseModel):
    role: Literal["member", "curator", "admin"]


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatAttachmentRef(BaseModel):
    url: str
    filename: str
    content_type: str


class ChatAttachmentOut(BaseModel):
    id: str
    url: str
    filename: str
    content_type: str
    size: int


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    scope_mode: Literal["scoped", "all_authorized"] = "scoped"
    tenant_id: int | None = None
    project_id: int | None = None
    session_id: int | None = None
    parent_message_id: int | None = None
    chat_history: list[ChatMessage] = Field(default_factory=list, max_length=20)
    attachments: list[ChatAttachmentRef] = Field(default_factory=list, max_length=5)
    model_id: str | None = None
    agent_mode: Literal[
        "pipeline",
        "research",
        "triage",
        "root_cause",
        "fix_plan",
        "knowledge_gap",
        "policy_compliance",
        "incident_commander",
        "onboarding_tutor",
    ] | None = None
    # Backward compatible toggle; when true and agent_mode is null, resolves to research mode.
    research_mode: bool = False
    web_search: bool = False
    regenerate_assistant_message_id: int | None = None
    edit_user_message_id: int | None = None
    skip_user_message_save: bool = Field(
        default=False,
        deprecated=True,
        description="Deprecated and ignored: the server derives this from regenerate and edit requests.",
    )

    @model_validator(mode="after")
    def validate_scope_contract(self) -> "ChatRequest":
        if self.scope_mode == "all_authorized":
            if self.tenant_id is not None or self.project_id is not None:
                raise ValueError("tenant_id and project_id must be omitted for all_authorized scope")
            if self.attachments:
                raise ValueError("attachments are not supported in all_authorized (generic) chat")
        elif self.tenant_id is None:
            raise ValueError("tenant_id is required for scoped chat")
        return self


class Citation(BaseModel):
    id: str | None = None
    source_name: str
    source_type: Literal[
        "document", "video", "email", "resolved_chat", "conversation_memory", "source_code",
        "github_issue", "github_pr", "github_wiki", "github_discussion", "github_commit",
        "slack_message", "confluence_page", "jira_issue",
        "ado_work_item", "ado_wiki", "sharepoint_document", "sharepoint_page",
        "teams_thread", "onenote_page", "resolved_incident",
        "web_search",
    ]
    snippet: str
    source_url: str | None = None
    page: int | None = None
    start_time: float | None = None
    end_time: float | None = None
    file_path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    language: str | None = None
    repo: str | None = None
    issue_number: int | None = None
    pr_number: int | None = None
    state: str | None = None
    author: str | None = None
    tenant_id: int | None = None
    tenant_name: str | None = None
    project_id: int | None = None
    project_name: str | None = None


class SolutionCard(BaseModel):
    answer: str
    confidence: float
    citations: list[Citation]
    used_general_knowledge: bool = False
    evidence_source_types: list[str] = Field(default_factory=list)


class IngestionStatusOut(BaseModel):
    job_id: int
    status: str
    source_name: str
    source_type: str


class TriggerKgExtractionRequest(BaseModel):
    tenant_id: int
    project_id: int
    source_name: str = Field(min_length=1)
    source_type: str = Field(min_length=1)


class KgExtractionOut(BaseModel):
    status: str
    chunks_processed: int = 0
    entities_created: int = 0
    relations_created: int = 0


class ReindexStatusOut(BaseModel):
    job_id: int
    status: str
    sources_total: int = 0
    sources_done: int = 0
    error_message: str | None = None


class IngestionJobOut(BaseModel):
    id: int
    tenant_id: int
    project_id: int
    source_type: str
    source_name: str
    source_url: str | None = None
    storage_provider: str | None = "local"
    status: str
    created_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)


class StreamEvent(BaseModel):
    type: Literal["token", "citation", "done", "error", "status", "agent_step"]
    payload: dict[str, Any]


# Chat Session schemas
class AgentStepOut(BaseModel):
    step: str
    detail: str
    data: dict[str, Any] | None = None


class VerificationOut(BaseModel):
    enabled: bool
    faithfulness: float
    supported_claims: list[str] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    verdict: str


class ChatMessageOut(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    created_at: UtcDatetime
    parent_message_id: int | None = None
    reply_count: int = 0
    attachments: list[ChatAttachmentRef] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    confidence: float | None = None
    model_id: str | None = None
    agent_mode: str | None = None
    mode_summary: dict[str, Any] | None = None
    agent_steps: list[AgentStepOut] = Field(default_factory=list)
    verification: VerificationOut | None = None
    context_graph_used: bool = False
    context_graph_result_count: int = 0
    context_graph_root_causes: list[str] = Field(default_factory=list)
    context_graph_actions: list[str] = Field(default_factory=list)
    answer_revised: bool = False
    status: Literal["streaming", "completed", "interrupted", "failed"] = "completed"
    run_id: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ChatMessagesPageOut(BaseModel):
    messages: list[ChatMessageOut]
    has_more: bool
    next_before_id: int | None = None


class ChatSessionSummaryOut(BaseModel):
    id: int
    title: str
    updated_at: UtcDatetime
    is_resolved: bool
    scope_mode: Literal["scoped", "all_authorized"] = "scoped"


class ThreadRequest(BaseModel):
    session_id: int
    parent_message_id: int
    message: str
    tenant_id: int
    project_id: int | None = None

class ThreadOut(BaseModel):
    parent_message: ChatMessageOut
    replies: list[ChatMessageOut]


class ChatSessionOut(BaseModel):
    id: int
    scope_mode: Literal["scoped", "all_authorized"] = "scoped"
    tenant_id: int | None
    project_id: int | None
    task_id: int | None = None
    title: str
    is_resolved: bool
    in_memory: bool
    created_at: UtcDatetime
    updated_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)


class ChatSessionDetailOut(ChatSessionOut):
    messages: list[ChatMessageOut]


class CreateChatSessionRequest(BaseModel):
    scope_mode: Literal["scoped", "all_authorized"] = "scoped"
    tenant_id: int | None = None
    project_id: int | None = None
    task_id: int | None = None
    title: str = Field(default="New Chat", max_length=255)

    @model_validator(mode="after")
    def validate_session_scope(self) -> "CreateChatSessionRequest":
        if self.scope_mode == "all_authorized":
            if self.tenant_id is not None or self.project_id is not None:
                raise ValueError("tenant_id and project_id must be omitted for all_authorized sessions")
            if self.task_id is not None:
                raise ValueError("task_id must be omitted for all_authorized sessions")
        elif self.tenant_id is None:
            raise ValueError("tenant_id is required for scoped sessions")
        return self


class UpdateChatSessionRequest(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    is_resolved: bool | None = None
    # Omit to leave unchanged, send null to clear, send an int to assign. The endpoint reads
    # model_fields_set to tell "omitted" from "explicit null".
    task_id: int | None = None


class TaskCreate(BaseModel):
    tenant_id: int
    project_id: int | None = None
    title: str = Field(default="New Task", max_length=255)


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    status: Literal["open", "done"] | None = None


class TaskOut(BaseModel):
    id: int
    tenant_id: int
    project_id: int | None
    title: str
    status: Literal["open", "done"]
    created_by_user_id: int
    created_at: UtcDatetime
    updated_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)


class GitIngestRequest(BaseModel):
    tenant_id: int
    project_id: int
    repo_url: str = Field(min_length=1)
    repo_name: str = ""


# ---------------------------------------------------------------------------
# Connector schemas
# ---------------------------------------------------------------------------


class ConnectorCatalogOut(BaseModel):
    id: str
    name: str
    description: str
    icon: str
    category: str
    auth_type: str
    supported_sources: list[str]
    is_featured: bool
    implemented: bool = True


class ConnectorInstanceOut(BaseModel):
    id: int
    tenant_id: int
    project_id: int | None
    connector_id: str
    display_name: str
    status: str
    config: dict[str, Any]
    last_sync_at: UtcDatetime | None
    created_at: UtcDatetime
    updated_at: UtcDatetime
    error_message: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ConnectorCreateRequest(BaseModel):
    connector_id: str
    tenant_id: int
    project_id: int | None = None
    access_token: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)


class ConnectorInstanceCreate(BaseModel):
    connector_id: str
    tenant_id: int
    project_id: int | None = None
    display_name: str | None = None
    token: str | None = None
    api_key: str | None = None
    credentials: dict[str, Any] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)


class ConnectorConfigUpdate(BaseModel):
    repos: list[str] | None = None
    source_types: list[str] | None = None
    channels: list[str] | None = None
    spaces: list[str] | None = None
    projects: list[str] | None = None
    sites: list[str] | None = None
    libraries: list[str] | None = None
    teams_channels: list[dict] | None = None
    onenote_sections: list[dict] | None = None
    organization: str | None = None
    base_url: str | None = None
    enabled: bool | None = None


class SyncLogOut(BaseModel):
    id: int
    connector_instance_id: int
    sync_type: str
    status: str
    items_synced: int
    status_message: str | None = None
    error_message: str | None = None
    started_at: UtcDatetime
    completed_at: UtcDatetime | None

    model_config = ConfigDict(from_attributes=True)


class SyncStatusOut(BaseModel):
    is_syncing: bool
    sync_log_id: int | None = None
    status_message: str | None = None
    items_synced: int = 0
    started_at: UtcDatetime | None = None
    elapsed_seconds: int | None = None


class AutomationCreate(BaseModel):
    tenant_id: int
    connector_instance_id: int
    name: str = Field(min_length=1, max_length=255)
    event_type: str = Field(min_length=1, max_length=64)
    event_filter: dict[str, Any] = Field(default_factory=dict)
    agent_mode: Literal[
        "pipeline",
        "research",
        "triage",
        "root_cause",
        "fix_plan",
        "knowledge_gap",
        "policy_compliance",
        "incident_commander",
        "onboarding_tutor",
    ]
    enabled: bool = True


class AutomationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    event_type: str | None = Field(default=None, min_length=1, max_length=64)
    event_filter: dict[str, Any] | None = None
    agent_mode: Literal[
        "pipeline",
        "research",
        "triage",
        "root_cause",
        "fix_plan",
        "knowledge_gap",
        "policy_compliance",
        "incident_commander",
        "onboarding_tutor",
    ] | None = None
    enabled: bool | None = None


class AutomationOut(BaseModel):
    id: int
    tenant_id: int
    project_id: int | None
    connector_instance_id: int
    name: str
    event_type: str
    event_filter: dict[str, Any]
    agent_mode: str
    enabled: bool
    created_at: UtcDatetime
    updated_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)


class AutomationRunOut(BaseModel):
    id: int
    automation_id: int
    tenant_id: int
    status: str
    trigger_summary: str
    input_text: str
    output: dict[str, Any]
    error_message: str | None = None
    started_at: UtcDatetime
    completed_at: UtcDatetime | None = None

    model_config = ConfigDict(from_attributes=True)


class ApproveAutomationRunRequest(BaseModel):
    publish_to_jira: bool = False
    comment: str | None = None


class SessionResolutionDraftOut(BaseModel):
    session_id: int
    tenant_id: int
    project_id: int | None = None
    problem: str = ""
    symptoms: list[Any] = Field(default_factory=list)
    environment: str = ""
    root_causes: list[Any] = Field(default_factory=list)
    fix_steps: list[Any] = Field(default_factory=list)
    verification: dict[str, Any] | None = None
    issue_key: str = "UNKNOWN"
    evidence_chunk_ids: list[str] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)


class ApproveSessionResolutionRequest(BaseModel):
    problem: str | None = None
    symptoms: list[Any] | None = None
    environment: str | None = None
    root_causes: list[Any] | None = None
    fix_steps: list[Any] | None = None
    verification: dict[str, Any] | None = None
    issue_key: str | None = None
    evidence_chunk_ids: list[str] | None = None
    citations: list[dict[str, Any]] | None = None


class IncidentResolutionOut(BaseModel):
    id: int
    automation_run_id: int | None = None
    session_id: int | None = None
    tenant_id: int
    project_id: int | None = None
    external_issue_key: str
    wrote_jira_comment: bool = False
    source_name: str
    in_memory: bool = True
    created_at: UtcDatetime


BriefingType = Literal["morning_focus", "end_of_day"]
ExternalIdentityProvider = Literal["jira", "github", "slack"]


class ExternalIdentityBinding(BaseModel):
    provider: ExternalIdentityProvider
    external_actor_id: str = Field(min_length=1, max_length=255)


class ExternalIdentityOut(BaseModel):
    id: int
    user_id: int
    tenant_id: int
    provider: str
    external_actor_id: str
    created_at: UtcDatetime
    updated_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)


class ExternalIdentityUpsert(BaseModel):
    tenant_id: int
    identities: list[ExternalIdentityBinding] = Field(default_factory=list)


class BriefingCreate(BaseModel):
    tenant_id: int
    name: str = Field(min_length=1, max_length=255)
    briefing_type: BriefingType
    project_ids: list[int] = Field(min_length=1)
    schedule_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    timezone: str = Field(min_length=1, max_length=64)
    enabled: bool = True


class BriefingUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    briefing_type: BriefingType | None = None
    project_ids: list[int] | None = Field(default=None, min_length=1)
    schedule_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    enabled: bool | None = None


class BriefingOut(BaseModel):
    id: int
    owner_user_id: int
    tenant_id: int
    name: str
    briefing_type: str
    project_ids: list[int]
    schedule_time: str
    timezone: str
    enabled: bool
    next_run_at: UtcDatetime | None = None
    last_evidence_cursor_at: UtcDatetime | None = None
    created_at: UtcDatetime
    updated_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)


class BriefingRunOut(BaseModel):
    id: int
    briefing_id: int
    tenant_id: int
    owner_user_id: int
    status: str
    window_start: UtcDatetime
    window_end: UtcDatetime
    input_text: str
    output: dict[str, Any]
    error_message: str | None = None
    started_at: UtcDatetime
    completed_at: UtcDatetime | None = None

    model_config = ConfigDict(from_attributes=True)
