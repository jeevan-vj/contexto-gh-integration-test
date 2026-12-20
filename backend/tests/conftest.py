import os
from collections.abc import Generator
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["AUTH_DISABLED"] = "false"
os.environ["JWT_SECRET_KEY"] = "test_secret_key_for_testing"
os.environ["OPENAI_API_KEY"] = "test-key"
# Unroutable on purpose: :6333 is the production Qdrant, so an unmocked call must fail instead of writing there.
os.environ["QDRANT_URL"] = "http://127.0.0.1:9"
# Redis defaults to :6379, the production Redis. Unroutable here, and chat run logs stay in-process.
os.environ["REDIS_URL"] = "redis://127.0.0.1:9/0"
os.environ["CELERY_BROKER_URL"] = "redis://127.0.0.1:9/0"
os.environ["CHAT_RUN_LOG_BACKEND"] = "memory"
os.environ["CONNECTOR_ENCRYPTION_KEY"] = "aWiimNxnpjoO9DlYNcU0Xz0zWwqEoHzGhzmoKvjU3kg="
os.environ["RAG_RERANKER_ENABLED"] = "false"
os.environ["RAG_GRADE_EVIDENCE_ENABLED"] = "false"
os.environ["RAG_KG_ENABLED"] = "false"
os.environ["RAG_CONTEXT_GRAPH_ENABLED"] = "false"
os.environ["RAG_HYBRID_SEARCH_ENABLED"] = "false"
os.environ["MCP_REQUIRE_API_KEY"] = "false"
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["EMBEDDING_CACHE_ENABLED"] = "false"
os.environ["CONNECTOR_GRAPH_REQUESTS_PER_SECOND"] = "0"
os.environ["CONNECTOR_JIRA_REQUESTS_PER_SECOND"] = "0"
os.environ["CONNECTOR_CONFLUENCE_REQUESTS_PER_SECOND"] = "0"

from app.api.deps import get_db
from app.connectors.rate_limit import InMemoryBudgetBackend, SourceApiLimiter
from app.models.db import Base, Project, Tenant, User
from app.security.auth import create_access_token, hash_password


@pytest.fixture(autouse=True)
def in_memory_api_limiter() -> Generator[SourceApiLimiter, None, None]:
    """Connector code never reaches a real Redis budget from tests."""
    limiter = SourceApiLimiter(InMemoryBudgetBackend())
    with (
        patch("app.connectors.native.atlassian.get_api_limiter", return_value=limiter),
        patch("app.connectors.graph.session.get_api_limiter", return_value=limiter),
    ):
        yield limiter


@pytest.fixture(scope="function")
def test_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def db_session(test_engine) -> Generator[Session, None, None]:
    TestingSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture(scope="function")
def client(db_session: Session) -> Generator[TestClient, None, None]:
    with patch("app.vectordb.client.QdrantClient") as mock_qdrant, \
         patch("app.vectordb.collections.get_qdrant_client") as mock_get_client:
        mock_instance = MagicMock()
        mock_qdrant.return_value = mock_instance
        mock_get_client.return_value = mock_instance
        mock_instance.get_collections.return_value = MagicMock(collections=[])
        mock_instance.collection_exists.return_value = True

        from app.main import app

        def override_get_db():
            try:
                yield db_session
            finally:
                pass

        app.dependency_overrides[get_db] = override_get_db
        with TestClient(app, raise_server_exceptions=False) as c:
            yield c
        app.dependency_overrides.clear()


@pytest.fixture
def test_tenant(db_session: Session) -> Tenant:
    tenant = Tenant(name="Test Tenant")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


@pytest.fixture
def other_tenant(db_session: Session) -> Tenant:
    tenant = Tenant(name="Other Tenant")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


@pytest.fixture
def test_project(db_session: Session, test_tenant: Tenant) -> Project:
    project = Project(name="Test Project", tenant_id=test_tenant.id)
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)
    return project


@pytest.fixture
def test_user(db_session: Session, test_tenant: Tenant) -> User:
    from sqlalchemy import update

    from app.models.db import user_tenants
    from app.security.rbac import ROLE_ADMIN

    user = User(email="test@example.com", hashed_password=hash_password("password123"))
    user.tenants.append(test_tenant)
    db_session.add(user)
    db_session.flush()
    db_session.execute(
        update(user_tenants)
        .where(user_tenants.c.user_id == user.id, user_tenants.c.tenant_id == test_tenant.id)
        .values(role=ROLE_ADMIN)
    )
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def auth_token(test_user: User) -> str:
    return create_access_token(
        subject=test_user.email,
        user_id=test_user.id,
        tenant_ids=[t.id for t in test_user.tenants],
    )


@pytest.fixture
def auth_headers(auth_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {auth_token}"}


@pytest.fixture
def mock_qdrant_client():
    with patch("app.vectordb.client.QdrantClient") as mock:
        mock_instance = MagicMock()
        mock.return_value = mock_instance
        mock_instance.collection_exists.return_value = True
        yield mock_instance


@pytest.fixture
def mock_openai_embeddings():
    with patch("app.llm.factory.get_embeddings") as mock:
        mock_instance = MagicMock()
        mock.return_value = mock_instance
        mock_instance.embed_query.return_value = [0.1] * 1536
        yield mock_instance


@pytest.fixture
def mock_openai_chat():
    with patch("app.llm.factory.get_chat_llm") as mock:
        mock_instance = MagicMock()
        mock.return_value = mock_instance
        mock_response = MagicMock()
        mock_response.content = '{"answer": "Test answer", "confidence": 0.9, "citations": []}'
        mock_instance.invoke.return_value = mock_response
        yield mock_instance


@pytest.fixture
def sample_chunks() -> list[dict]:
    return [
        {
            "id": "chunk-1",
            "score": 0.95,
            "payload": {
                "chunk_text": "This is sample content about authentication.",
                "source_name": "auth_guide.pdf",
                "source_type": "document",
                "page": 5,
                "tenant_id": 1,
                "project_id": 1,
            },
        },
        {
            "id": "chunk-2",
            "score": 0.88,
            "payload": {
                "chunk_text": "Video transcript about setup process.",
                "source_name": "setup_kt.mp4",
                "source_type": "video",
                "video_start_time": 120.5,
                "video_end_time": 180.0,
                "tenant_id": 1,
                "project_id": 1,
            },
        },
    ]
