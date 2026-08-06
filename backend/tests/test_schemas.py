import pytest
from pydantic import ValidationError

from app.models.schemas import (
    ChatRequest,
    Citation,
    LoginRequest,
    RegisterRequest,
    SolutionCard,
    StreamEvent,
)


class TestRegisterRequest:
    def test_valid_request(self):
        req = RegisterRequest(email="user@test.com", password="password123", tenant_name="Tenant")
        assert req.email == "user@test.com"
        assert req.tenant_name == "Tenant"

    def test_invalid_email(self):
        with pytest.raises(ValidationError):
            RegisterRequest(email="not-an-email", password="password123", tenant_name="Tenant")

    def test_short_password(self):
        with pytest.raises(ValidationError):
            RegisterRequest(email="user@test.com", password="short", tenant_name="Tenant")

    def test_password_exactly_8_chars(self):
        req = RegisterRequest(email="user@test.com", password="12345678", tenant_name="Tenant")
        assert len(req.password) == 8


class TestLoginRequest:
    def test_valid_request(self):
        req = LoginRequest(email="user@test.com", password="anypassword")
        assert req.email == "user@test.com"

    def test_invalid_email(self):
        with pytest.raises(ValidationError):
            LoginRequest(email="invalid", password="password")


class TestChatRequest:
    def test_valid_request(self):
        req = ChatRequest(message="How to configure auth?", tenant_id=1, project_id=2)
        assert req.message == "How to configure auth?"
        assert req.tenant_id == 1
        assert req.project_id == 2
        assert req.web_search is False

    def test_explicit_web_search_request(self):
        req = ChatRequest(message="Find current guidance", tenant_id=1, web_search=True)
        assert req.web_search is True

    def test_optional_project_id(self):
        req = ChatRequest(message="Question", tenant_id=1)
        assert req.project_id is None

    def test_empty_message(self):
        with pytest.raises(ValidationError):
            ChatRequest(message="", tenant_id=1)


class TestCitation:
    def test_document_citation(self):
        citation = Citation(source_name="guide.pdf", source_type="document", snippet="Content here", page=5)
        assert citation.source_type == "document"
        assert citation.page == 5
        assert citation.start_time is None

    def test_video_citation(self):
        citation = Citation(source_name="demo.mp4", source_type="video", snippet="Transcript", start_time=60.0, end_time=120.0)
        assert citation.source_type == "video"
        assert citation.start_time == 60.0
        assert citation.end_time == 120.0

    def test_email_citation(self):
        citation = Citation(source_name="thread.eml", source_type="email", snippet="Email content")
        assert citation.source_type == "email"

    def test_invalid_source_type(self):
        with pytest.raises(ValidationError):
            Citation(source_name="file.txt", source_type="unknown", snippet="Content")


class TestSolutionCard:
    def test_valid_solution(self):
        card = SolutionCard(
            answer="Configure OAuth2 in settings.",
            confidence=0.85,
            citations=[Citation(source_name="guide.pdf", source_type="document", snippet="OAuth2 setup")],
        )
        assert card.confidence == 0.85
        assert len(card.citations) == 1

    def test_empty_citations(self):
        card = SolutionCard(answer="No sources found.", confidence=0.3, citations=[])
        assert card.citations == []


class TestStreamEvent:
    def test_token_event(self):
        event = StreamEvent(type="token", payload={"text": "Hello "})
        assert event.type == "token"

    def test_citation_event(self):
        event = StreamEvent(type="citation", payload={"source_name": "doc.pdf"})
        assert event.type == "citation"

    def test_done_event(self):
        event = StreamEvent(type="done", payload={})
        assert event.type == "done"

    def test_error_event(self):
        event = StreamEvent(type="error", payload={"message": "Something went wrong"})
        assert event.type == "error"

    def test_invalid_type(self):
        with pytest.raises(ValidationError):
            StreamEvent(type="invalid", payload={})
