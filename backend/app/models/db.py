import json
from datetime import datetime

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from app.config import get_settings
from app.timeutil import utc_now_naive

settings = get_settings()
engine = create_engine(settings.database_url, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


class Base(DeclarativeBase):
    pass


user_tenants = Table(
    "user_tenants",
    Base.metadata,
    Column("user_id", ForeignKey("users.id"), primary_key=True),
    Column("tenant_id", ForeignKey("tenants.id"), primary_key=True),
    Column("role", String(32), nullable=False, server_default="member"),
)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)

    tenants: Mapped[list["Tenant"]] = relationship(secondary=user_tenants, back_populates="users")


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    persona_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    index_embedding_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    index_embedding_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    index_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    index_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)

    users: Mapped[list[User]] = relationship(secondary=user_tenants, back_populates="tenants")
    projects: Mapped[list["Project"]] = relationship(back_populates="tenant", cascade="all,delete")


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    persona_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)

    tenant: Mapped[Tenant] = relationship(back_populates="projects")


class ProjectMember(Base):
    """Explicit project ACL. A row limits a non-admin to that project."""

    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("user_id", "project_id", name="uq_project_members_user_project"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)


class ReindexJob(Base):
    __tablename__ = "reindex_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tenant_id: Mapped[int] = mapped_column(Integer, index=True)
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="queued")
    sources_total: Mapped[int] = mapped_column(Integer, default=0)
    sources_done: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tenant_id: Mapped[int] = mapped_column(Integer, index=True)
    project_id: Mapped[int] = mapped_column(Integer, index=True)
    source_type: Mapped[str] = mapped_column(String(32))
    source_name: Mapped[str] = mapped_column(String(255))
    source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    storage_provider: Mapped[str | None] = mapped_column(String(32), nullable=True, default="local")
    status: Mapped[str] = mapped_column(String(32), default="queued")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)


class ConnectorInstance(Base):
    __tablename__ = "connector_instances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    connector_id: Mapped[str] = mapped_column(String(64), index=True)
    display_name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default="active")
    auth_data_encrypted: Mapped[str] = mapped_column(Text)
    config_json: Mapped[str] = mapped_column(Text, default="{}")
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sync_cursor: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive)
    error_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Null falls back to SYNC_INTERVAL_HOURS / CONNECTOR_FULL_RECONCILE_INTERVAL_HOURS.
    refresh_freq_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prune_freq_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_pruned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    tenant: Mapped[Tenant] = relationship()
    project: Mapped[Project | None] = relationship()

    @property
    def config(self) -> dict:
        try:
            return json.loads(self.config_json) if self.config_json else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    @config.setter
    def config(self, value: dict) -> None:
        self.config_json = json.dumps(value) if value else "{}"


class SyncLog(Base):
    __tablename__ = "sync_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    connector_instance_id: Mapped[int] = mapped_column(ForeignKey("connector_instances.id", ondelete="CASCADE"), index=True)
    sync_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), default="running")
    items_synced: Mapped[int] = mapped_column(Integer, default=0)
    status_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Connector framework attempt state (ADR-0005).
    window_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    window_end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    config_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    checkpoint_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    pending_cursor_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    docs_fetched: Mapped[int] = mapped_column(Integer, default=0)
    failure_count: Mapped[int] = mapped_column(Integer, default=0)
    batches_queued: Mapped[int] = mapped_column(Integer, default=0)
    batches_done: Mapped[int] = mapped_column(Integer, default=0)
    fetch_completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Stop signal: the fetch loop checks it before every slice and batch.
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    connector_instance: Mapped[ConnectorInstance] = relationship()


class ConnectorSyncError(Base):
    """Document or entity failure recorded by a connector framework attempt."""

    __tablename__ = "connector_sync_errors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    sync_log_id: Mapped[int] = mapped_column(ForeignKey("sync_logs.id", ondelete="CASCADE"), index=True)
    connector_instance_id: Mapped[int] = mapped_column(
        ForeignKey("connector_instances.id", ondelete="CASCADE"), index=True
    )
    tenant_id: Mapped[int] = mapped_column(Integer, index=True)
    source_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    message: Mapped[str] = mapped_column(String(1024))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)


class ConnectorDocBatch(Base):
    """Fetched documents waiting for the connector_index queue. Payload holds no tenant or project."""

    __tablename__ = "connector_doc_batches"
    __table_args__ = (UniqueConstraint("sync_log_id", "batch_num", name="uq_connector_doc_batches_attempt_num"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    sync_log_id: Mapped[int] = mapped_column(ForeignKey("sync_logs.id", ondelete="CASCADE"), index=True)
    connector_instance_id: Mapped[int] = mapped_column(
        ForeignKey("connector_instances.id", ondelete="CASCADE"), index=True
    )
    tenant_id: Mapped[int] = mapped_column(Integer, index=True)
    batch_num: Mapped[int] = mapped_column(Integer)
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)


class ConnectorCheckpoint(Base):
    """Checkpoint for resumable sync (Onyx-style)."""

    __tablename__ = "connector_checkpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    connector_instance_id: Mapped[int] = mapped_column(
        ForeignKey("connector_instances.id", ondelete="CASCADE"), unique=True, index=True
    )
    checkpoint_data: Mapped[str] = mapped_column(Text, default="{}")  # JSON: last_repo, last_source_type
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive)

    connector_instance: Mapped[ConnectorInstance] = relationship()


class ConnectorSyncItem(Base):
    """Tracks per-item sync metadata for delta crawling."""

    __tablename__ = "connector_sync_items"
    __table_args__ = (
        UniqueConstraint(
            "connector_instance_id",
            "source_name",
            "source_type",
            name="uq_connector_sync_items_instance_source",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    connector_instance_id: Mapped[int] = mapped_column(
        ForeignKey("connector_instances.id", ondelete="CASCADE"), index=True
    )
    source_name: Mapped[str] = mapped_column(String(512), index=True)
    source_type: Mapped[str] = mapped_column(String(64), index=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    external_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive)

    connector_instance: Mapped[ConnectorInstance] = relationship()


class Automation(Base):
    __tablename__ = "automations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    connector_instance_id: Mapped[int] = mapped_column(ForeignKey("connector_instances.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    event_filter_json: Mapped[str] = mapped_column(Text, default="{}")
    agent_mode: Mapped[str] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive)

    tenant: Mapped[Tenant] = relationship()
    project: Mapped[Project | None] = relationship()
    connector_instance: Mapped[ConnectorInstance] = relationship()

    @property
    def event_filter(self) -> dict:
        try:
            return json.loads(self.event_filter_json) if self.event_filter_json else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    @event_filter.setter
    def event_filter(self, value: dict) -> None:
        self.event_filter_json = json.dumps(value) if value else "{}"


class AutomationRun(Base):
    __tablename__ = "automation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), default="running")
    trigger_summary: Mapped[str] = mapped_column(String(512), default="")
    input_text: Mapped[str] = mapped_column(Text, default="")
    output_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    automation: Mapped[Automation] = relationship()
    tenant: Mapped[Tenant] = relationship()

    @property
    def output(self) -> dict:
        try:
            return json.loads(self.output_json) if self.output_json else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    @output.setter
    def output(self, value: dict) -> None:
        self.output_json = json.dumps(value) if value else "{}"


class IncidentResolution(Base):
    __tablename__ = "incident_resolutions"
    __table_args__ = (
        Index(
            "uq_incident_resolutions_tenant_session",
            "tenant_id",
            "session_id",
            unique=True,
            sqlite_where=text("session_id IS NOT NULL"),
            postgresql_where=text("session_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    automation_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("automation_runs.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    connector_instance_id: Mapped[int | None] = mapped_column(
        ForeignKey("connector_instances.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    session_id: Mapped[int | None] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    external_issue_key: Mapped[str] = mapped_column(String(128), index=True)
    summary_json: Mapped[str] = mapped_column(Text, default="{}")
    approved_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive)

    tenant: Mapped[Tenant] = relationship()
    project: Mapped[Project | None] = relationship()
    automation_run: Mapped[AutomationRun | None] = relationship()
    connector_instance: Mapped[ConnectorInstance | None] = relationship()
    session: Mapped["ChatSession | None"] = relationship()
    approved_by_user: Mapped[User] = relationship()

    @property
    def summary(self) -> dict:
        try:
            return json.loads(self.summary_json) if self.summary_json else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    @summary.setter
    def summary(self, value: dict) -> None:
        self.summary_json = json.dumps(value) if value else "{}"


class UserExternalIdentity(Base):
    """Maps a Contexto user to an external provider actor ID (Jira/GitHub/Slack)."""

    __tablename__ = "user_external_identities"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "tenant_id",
            "provider",
            name="uq_user_external_identities_user_tenant_provider",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(32), index=True)  # jira|github|slack
    external_actor_id: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive)

    user: Mapped[User] = relationship()
    tenant: Mapped[Tenant] = relationship()


class BriefingDefinition(Base):
    __tablename__ = "briefing_definitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    briefing_type: Mapped[str] = mapped_column(String(32), index=True)  # morning_focus|end_of_day
    project_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    schedule_time: Mapped[str] = mapped_column(String(5))  # HH:MM
    timezone: Mapped[str] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(default=True, index=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    last_evidence_cursor_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive)

    owner_user: Mapped[User] = relationship()
    tenant: Mapped[Tenant] = relationship()

    @property
    def project_ids(self) -> list[int]:
        try:
            raw = json.loads(self.project_ids_json) if self.project_ids_json else []
            return [int(x) for x in raw]
        except (json.JSONDecodeError, TypeError, ValueError):
            return []

    @project_ids.setter
    def project_ids(self, value: list[int]) -> None:
        self.project_ids_json = json.dumps([int(x) for x in value]) if value else "[]"


class BriefingRun(Base):
    __tablename__ = "briefing_runs"
    __table_args__ = (
        UniqueConstraint(
            "briefing_id",
            "window_start",
            "window_end",
            name="uq_briefing_runs_briefing_window",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    briefing_id: Mapped[int] = mapped_column(
        ForeignKey("briefing_definitions.id", ondelete="CASCADE"), index=True
    )
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    window_start: Mapped[datetime] = mapped_column(DateTime, index=True)
    window_end: Mapped[datetime] = mapped_column(DateTime, index=True)
    input_text: Mapped[str] = mapped_column(Text, default="")
    output_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    briefing: Mapped[BriefingDefinition] = relationship()
    tenant: Mapped[Tenant] = relationship()
    owner_user: Mapped[User] = relationship()

    @property
    def output(self) -> dict:
        try:
            return json.loads(self.output_json) if self.output_json else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    @output.setter
    def output(self, value: dict) -> None:
        self.output_json = json.dumps(value) if value else "{}"


class ApiKey(Base):
    """Tenant-scoped API key for OpenAI-compatible and automation access."""

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(128), default="default")
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    key_prefix: Mapped[str] = mapped_column(String(32))
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)

    tenant: Mapped["Tenant"] = relationship()
    project: Mapped["Project | None"] = relationship()


class Task(Base):
    """A unit of work under a project. Groups chat sessions for cross-session memory (ADR-0007)."""

    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), default="New Task")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # "open" | "done"
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive)

    tenant: Mapped[Tenant] = relationship()
    project: Mapped[Project | None] = relationship()
    created_by_user: Mapped[User] = relationship()


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    scope_mode: Mapped[str] = mapped_column(String(32), default="scoped", index=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), default="New Chat")
    is_resolved: Mapped[bool] = mapped_column(default=False)
    in_memory: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, onupdate=utc_now_naive)

    user: Mapped[User] = relationship()
    tenant: Mapped[Tenant | None] = relationship()
    project: Mapped[Project | None] = relationship()
    task: Mapped[Task | None] = relationship()
    messages: Mapped[list["ChatMessageDB"]] = relationship(back_populates="session", cascade="all,delete-orphan", order_by="ChatMessageDB.created_at")


class ChatMessageDB(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    parent_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="CASCADE"), 
        nullable=True, 
        index=True
    )  # NULL = main thread, set = thread reply
    role: Mapped[str] = mapped_column(String(16))  # "user" or "assistant"
    content: Mapped[str] = mapped_column(String(65535))
    attachments_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    citations_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(nullable=True)
    model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    node_timings_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    agent_trace_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "streaming" | "completed" | "interrupted" | "failed" (STREAM-004)
    status: Mapped[str] = mapped_column(String(16), default="completed", server_default="completed")
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive)

    session: Mapped[ChatSession] = relationship(back_populates="messages")

    @property
    def attachments(self) -> list[dict]:
        if not self.attachments_json:
            return []
        try:
            return json.loads(self.attachments_json)
        except (json.JSONDecodeError, TypeError):
            return []

    @attachments.setter
    def attachments(self, value: list[dict]) -> None:
        self.attachments_json = json.dumps(value) if value else None

    # Self-referential relationship for threads
    replies: Mapped[list["ChatMessageDB"]] = relationship(
        back_populates="parent",
        cascade="all,delete-orphan"
    )
    parent: Mapped["ChatMessageDB | None"] = relationship(
        back_populates="replies",
        remote_side=[id]
    )


class AuditLog(Base):
    """Append-only record of queries, syncs, webhooks, approvals and external writes."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    initiator_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    tenant_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    resource_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    event_metadata: Mapped[str | None] = mapped_column("metadata", Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)


@event.listens_for(AuditLog, "before_update")
def _reject_audit_log_update(_mapper, _connection, _target) -> None:
    raise PermissionError("audit_log is append-only")


@event.listens_for(AuditLog, "before_delete")
def _reject_audit_log_delete(_mapper, _connection, _target) -> None:
    raise PermissionError("audit_log is append-only")


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _ensure_task_tables()
    _ensure_chat_session_columns()
    _ensure_chat_message_columns()
    _ensure_tenant_index_columns()
    _ensure_persona_columns()
    _ensure_api_keys_table()
    _ensure_connector_tables()
    _ensure_connector_checkpoint()
    _ensure_connector_sync_items()
    _ensure_connector_framework_columns()
    _ensure_automation_tables()
    _ensure_incident_resolution_table()
    _ensure_briefing_tables()
    _ensure_project_acl_tables()
    _ensure_reindex_jobs_table()
    _ensure_user_tenant_role_column()


def _ensure_user_tenant_role_column() -> None:
    inspector = inspect(engine)
    try:
        columns = {column["name"] for column in inspector.get_columns("user_tenants")}
    except Exception:
        return
    if "role" in columns:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE user_tenants ADD COLUMN role VARCHAR(32) DEFAULT 'member'"))
        conn.execute(text("UPDATE user_tenants SET role = 'admin' WHERE role IS NULL OR role = 'member'"))


def _ensure_tenant_index_columns() -> None:
    inspector = inspect(engine)
    try:
        columns = {column["name"] for column in inspector.get_columns("tenants")}
    except Exception:
        return

    statements: list[str] = []
    if "index_embedding_provider" not in columns:
        statements.append("ALTER TABLE tenants ADD COLUMN index_embedding_provider VARCHAR(32)")
    if "index_embedding_model" not in columns:
        statements.append("ALTER TABLE tenants ADD COLUMN index_embedding_model VARCHAR(128)")
    if "index_updated_at" not in columns:
        datetime_type = "TIMESTAMP" if engine.dialect.name == "postgresql" else "DATETIME"
        statements.append(f"ALTER TABLE tenants ADD COLUMN index_updated_at {datetime_type}")
    if "index_fingerprint" not in columns:
        statements.append("ALTER TABLE tenants ADD COLUMN index_fingerprint VARCHAR(64)")

    if not statements:
        return

    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def _ensure_persona_columns() -> None:
    inspector = inspect(engine)
    for table, column, ddl in [
        ("tenants", "persona_prompt", "ALTER TABLE tenants ADD COLUMN persona_prompt TEXT"),
        ("projects", "persona_prompt", "ALTER TABLE projects ADD COLUMN persona_prompt TEXT"),
    ]:
        try:
            columns = {c["name"] for c in inspector.get_columns(table)}
        except Exception:
            continue
        if column not in columns:
            with engine.begin() as conn:
                conn.execute(text(ddl))


def _ensure_api_keys_table() -> None:
    inspector = inspect(engine)
    if "api_keys" not in inspector.get_table_names():
        Base.metadata.create_all(bind=engine, tables=[ApiKey.__table__])


def _ensure_chat_session_columns() -> None:
    """Backfill newly introduced ChatSession columns for existing databases."""
    inspector = inspect(engine)
    try:
        columns = {column["name"]: column for column in inspector.get_columns("chat_sessions")}
    except Exception:
        return

    statements: list[str] = []
    if "is_resolved" not in columns:
        statements.append("ALTER TABLE chat_sessions ADD COLUMN is_resolved BOOLEAN NOT NULL DEFAULT FALSE")
    if "in_memory" not in columns:
        statements.append("ALTER TABLE chat_sessions ADD COLUMN in_memory BOOLEAN NOT NULL DEFAULT FALSE")
    if "scope_mode" not in columns:
        statements.append(
            "ALTER TABLE chat_sessions ADD COLUMN scope_mode VARCHAR(32) NOT NULL DEFAULT 'scoped'"
        )
    if "task_id" not in columns:
        statements.append("ALTER TABLE chat_sessions ADD COLUMN task_id INTEGER")

    if not statements:
        # Still may need to widen tenant_id nullability for all_authorized sessions.
        pass
    else:
        with engine.begin() as conn:
            for statement in statements:
                conn.execute(text(statement))

    # Make tenant_id nullable for generic sessions (PostgreSQL / SQLite best-effort).
    try:
        tenant_col = columns.get("tenant_id")
        if tenant_col is not None and not tenant_col.get("nullable", False):
            dialect = engine.dialect.name
            with engine.begin() as conn:
                if dialect == "postgresql":
                    conn.execute(text("ALTER TABLE chat_sessions ALTER COLUMN tenant_id DROP NOT NULL"))
                elif dialect == "sqlite":
                    # SQLite cannot reliably ALTER nullability; create_all/new DBs are fine.
                    # Existing SQLite test DBs recreate via fixtures.
                    pass
    except Exception:
        pass


def _ensure_connector_tables() -> None:
    """Ensure connector_instances and sync_logs tables exist with all columns."""
    inspector = inspect(engine)
    existing = inspector.get_table_names()

    if "connector_instances" not in existing or "sync_logs" not in existing:
        Base.metadata.create_all(bind=engine, tables=[
            ConnectorInstance.__table__,
            SyncLog.__table__,
        ])

    if "sync_logs" in existing:
        columns = {c["name"] for c in inspector.get_columns("sync_logs")}
        stmts: list[str] = []
        if "status_message" not in columns:
            stmts.append("ALTER TABLE sync_logs ADD COLUMN status_message VARCHAR(512)")
        if stmts:
            with engine.begin() as conn:
                for s in stmts:
                    conn.execute(text(s))


def _ensure_connector_checkpoint() -> None:
    """Ensure connector_checkpoints table exists."""
    inspector = inspect(engine)
    if "connector_checkpoints" not in inspector.get_table_names():
        Base.metadata.create_all(bind=engine, tables=[ConnectorCheckpoint.__table__])


def _ensure_connector_sync_items() -> None:
    """Ensure connector_sync_items table exists."""
    inspector = inspect(engine)
    if "connector_sync_items" not in inspector.get_table_names():
        Base.metadata.create_all(bind=engine, tables=[ConnectorSyncItem.__table__])


def _ensure_connector_framework_columns() -> None:
    """Backfill connector framework attempt columns and the failure table (ADR-0005, Alembic 0006)."""
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    datetime_type = "TIMESTAMP" if engine.dialect.name == "postgresql" else "DATETIME"
    wanted = {
        "sync_logs": {
            "window_start": datetime_type,
            "window_end": datetime_type,
            "config_hash": "VARCHAR(64)",
            "checkpoint_json": "TEXT",
            "pending_cursor_json": "TEXT",
            "docs_fetched": "INTEGER NOT NULL DEFAULT 0",
            "failure_count": "INTEGER NOT NULL DEFAULT 0",
            "batches_queued": "INTEGER NOT NULL DEFAULT 0",
            "batches_done": "INTEGER NOT NULL DEFAULT 0",
            "fetch_completed_at": datetime_type,
            "cancel_requested_at": datetime_type,
        },
        "connector_instances": {
            "refresh_freq_seconds": "INTEGER",
            "prune_freq_seconds": "INTEGER",
            "last_pruned_at": datetime_type,
        },
    }
    statements: list[str] = []
    for table, columns in wanted.items():
        if table not in tables:
            continue
        existing = {column["name"] for column in inspector.get_columns(table)}
        statements.extend(
            f"ALTER TABLE {table} ADD COLUMN {name} {ddl}" for name, ddl in columns.items() if name not in existing
        )
    if statements:
        with engine.begin() as conn:
            for statement in statements:
                conn.execute(text(statement))
    if "connector_sync_errors" not in tables:
        Base.metadata.create_all(bind=engine, tables=[ConnectorSyncError.__table__])
    if "connector_doc_batches" not in tables:
        Base.metadata.create_all(bind=engine, tables=[ConnectorDocBatch.__table__])


def _ensure_automation_tables() -> None:
    """Ensure automations and automation_runs tables exist."""
    inspector = inspect(engine)
    existing = inspector.get_table_names()
    tables = []
    if "automations" not in existing:
        tables.append(Automation.__table__)
    if "automation_runs" not in existing:
        tables.append(AutomationRun.__table__)
    if tables:
        Base.metadata.create_all(bind=engine, tables=tables)


def _ensure_task_tables() -> None:
    """Create the tasks table for local databases that skip Alembic (ADR-0007)."""
    inspector = inspect(engine)
    if "tasks" not in inspector.get_table_names():
        Base.metadata.create_all(bind=engine, tables=[Task.__table__])


def _ensure_incident_resolution_table() -> None:
    inspector = inspect(engine)
    if "incident_resolutions" not in inspector.get_table_names():
        Base.metadata.create_all(bind=engine, tables=[IncidentResolution.__table__])
        return

    columns = {column["name"] for column in inspector.get_columns("incident_resolutions")}
    dialect = engine.dialect.name
    statements: list[str] = []
    if "session_id" not in columns:
        statements.append("ALTER TABLE incident_resolutions ADD COLUMN session_id INTEGER")
    if dialect == "postgresql":
        statements.append("ALTER TABLE incident_resolutions ALTER COLUMN automation_run_id DROP NOT NULL")
        statements.append("ALTER TABLE incident_resolutions ALTER COLUMN connector_instance_id DROP NOT NULL")
    if statements:
        with engine.begin() as conn:
            for statement in statements:
                try:
                    conn.execute(text(statement))
                except Exception:
                    continue

    existing_indexes = {index["name"] for index in inspector.get_indexes("incident_resolutions")}
    if "uq_incident_resolutions_tenant_session" not in existing_indexes:
        with engine.begin() as conn:
            if dialect == "postgresql":
                conn.execute(
                    text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS uq_incident_resolutions_tenant_session "
                        "ON incident_resolutions (tenant_id, session_id) WHERE session_id IS NOT NULL"
                    )
                )
            elif dialect == "sqlite":
                conn.execute(
                    text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS uq_incident_resolutions_tenant_session "
                        "ON incident_resolutions (tenant_id, session_id) WHERE session_id IS NOT NULL"
                    )
                )


def _ensure_briefing_tables() -> None:
    """Ensure briefing identity/definition/run tables exist."""
    inspector = inspect(engine)
    existing = inspector.get_table_names()
    tables = []
    if "user_external_identities" not in existing:
        tables.append(UserExternalIdentity.__table__)
    if "briefing_definitions" not in existing:
        tables.append(BriefingDefinition.__table__)
    if "briefing_runs" not in existing:
        tables.append(BriefingRun.__table__)
    if tables:
        Base.metadata.create_all(bind=engine, tables=tables)


def _ensure_reindex_jobs_table() -> None:
    inspector = inspect(engine)
    if "reindex_jobs" not in inspector.get_table_names():
        Base.metadata.create_all(bind=engine, tables=[ReindexJob.__table__])


def _ensure_audit_log_triggers(bind=None) -> None:
    """Reject UPDATE and DELETE in the database, not only through the ORM."""
    bind = bind or engine
    dialect = bind.dialect.name
    if dialect == "sqlite":
        statements = (
            "CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log "
            "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END",
            "CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log "
            "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END",
        )
    elif dialect == "postgresql":
        statements = (
            "CREATE OR REPLACE FUNCTION audit_log_reject_mutation() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION 'audit_log is append-only'; END; $$ LANGUAGE plpgsql",
            "DROP TRIGGER IF EXISTS audit_log_no_update ON audit_log",
            "CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log "
            "FOR EACH ROW EXECUTE FUNCTION audit_log_reject_mutation()",
            "DROP TRIGGER IF EXISTS audit_log_no_delete ON audit_log",
            "CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log "
            "FOR EACH ROW EXECUTE FUNCTION audit_log_reject_mutation()",
        )
    else:
        return
    with bind.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def _ensure_project_acl_tables() -> None:
    """Create project_members and audit_log when a local DB skips Alembic."""
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    tables = []
    if "project_members" not in existing:
        tables.append(ProjectMember.__table__)
    if "audit_log" not in existing:
        tables.append(AuditLog.__table__)
    if tables:
        Base.metadata.create_all(bind=engine, tables=tables)
    if "audit_log" in set(inspect(engine).get_table_names()):
        _ensure_audit_log_triggers()


def _ensure_chat_message_columns() -> None:
    """Backfill newly introduced ChatMessageDB columns for existing databases."""
    inspector = inspect(engine)
    try:
        columns = {column["name"] for column in inspector.get_columns("chat_messages")}
    except Exception:
        return

    statements: list[str] = []
    if "attachments_json" not in columns:
        statements.append("ALTER TABLE chat_messages ADD COLUMN attachments_json TEXT")
    if "citations_json" not in columns:
        statements.append("ALTER TABLE chat_messages ADD COLUMN citations_json TEXT")
    if "confidence" not in columns:
        statements.append("ALTER TABLE chat_messages ADD COLUMN confidence FLOAT")
    if "model_id" not in columns:
        statements.append("ALTER TABLE chat_messages ADD COLUMN model_id VARCHAR(128)")
    if "node_timings_json" not in columns:
        statements.append("ALTER TABLE chat_messages ADD COLUMN node_timings_json TEXT")
    if "agent_trace_json" not in columns:
        statements.append("ALTER TABLE chat_messages ADD COLUMN agent_trace_json TEXT")
    if "status" not in columns:
        statements.append("ALTER TABLE chat_messages ADD COLUMN status VARCHAR(16) NOT NULL DEFAULT 'completed'")
    if "run_id" not in columns:
        statements.append("ALTER TABLE chat_messages ADD COLUMN run_id VARCHAR(36)")
        statements.append("CREATE INDEX IF NOT EXISTS ix_chat_messages_run_id ON chat_messages (run_id)")

    if not statements:
        return

    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))
