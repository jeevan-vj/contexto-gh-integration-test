import json
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, Table, Column, create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from app.config import get_settings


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
)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    tenants: Mapped[list["Tenant"]] = relationship(secondary=user_tenants, back_populates="users")


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    users: Mapped[list[User]] = relationship(secondary=user_tenants, back_populates="tenants")
    projects: Mapped[list["Project"]] = relationship(back_populates="tenant", cascade="all,delete")


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    tenant: Mapped[Tenant] = relationship(back_populates="projects")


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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    error_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)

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
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    connector_instance: Mapped[ConnectorInstance] = relationship()


class ConnectorCheckpoint(Base):
    """Checkpoint for resumable sync (Onyx-style)."""

    __tablename__ = "connector_checkpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    connector_instance_id: Mapped[int] = mapped_column(
        ForeignKey("connector_instances.id", ondelete="CASCADE"), unique=True, index=True
    )
    checkpoint_data: Mapped[str] = mapped_column(Text, default="{}")  # JSON: last_repo, last_source_type
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    connector_instance: Mapped[ConnectorInstance] = relationship()


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), default="New Chat")
    is_resolved: Mapped[bool] = mapped_column(default=False)
    in_memory: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user: Mapped[User] = relationship()
    tenant: Mapped[Tenant] = relationship()
    project: Mapped[Project | None] = relationship()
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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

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


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _ensure_chat_session_columns()
    _ensure_chat_message_columns()
    _ensure_connector_tables()
    _ensure_connector_checkpoint()


def _ensure_chat_session_columns() -> None:
    """Backfill newly introduced ChatSession columns for existing databases."""
    inspector = inspect(engine)
    try:
        columns = {column["name"] for column in inspector.get_columns("chat_sessions")}
    except Exception:
        return

    statements: list[str] = []
    if "is_resolved" not in columns:
        statements.append("ALTER TABLE chat_sessions ADD COLUMN is_resolved BOOLEAN NOT NULL DEFAULT FALSE")
    if "in_memory" not in columns:
        statements.append("ALTER TABLE chat_sessions ADD COLUMN in_memory BOOLEAN NOT NULL DEFAULT FALSE")

    if not statements:
        return

    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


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

    if not statements:
        return

    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))
