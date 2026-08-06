import queue
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.agents.grade_evidence import route_after_grade
from app.agents.graph import _route_after_web_search
from app.agents.state import AgentState
from app.agents.synthesis import _build_citations_from_ids, _build_evidence_with_ids
from app.agents.stream_events import STATUS_MESSAGES
from app.agents.web_search import normalize_tavily_results, web_search_node
from app.models.schemas import Citation


def _settings(**overrides):
    values = {
        "rag_grade_evidence_enabled": True,
        "rag_llm_grade_enabled": False,
        "rag_max_retrieve_passes": 2,
        "rag_web_search_enabled": True,
        "tavily_api_key": "test-key",
        "rag_web_search_max_results": 3,
        "rag_web_search_timeout_seconds": 2.0,
        "policy_mode_strict": True,
    }
    values.update(overrides)
    return MagicMock(**values)


class TestNormalizeTavilyResults:
    def test_normalizes_filters_and_deduplicates_results(self):
        results = [
            {
                "title": "Example result",
                "url": "https://example.com/path",
                "content": "Useful content",
                "score": 0.8,
            },
            {
                "title": "Duplicate",
                "url": "https://example.com/path",
                "content": "Duplicate content",
            },
            {"title": "Insecure", "url": "http://example.com/nope", "content": "No"},
            {"title": "Malformed", "url": "not-a-url", "content": "No"},
            {"title": "Empty", "url": "https://empty.example", "content": ""},
        ]

        normalized = normalize_tavily_results(results, fetched_at="2026-08-06T00:00:00+00:00", max_results=5)

        assert len(normalized) == 1
        chunk = normalized[0]
        assert chunk["id"].startswith("web:")
        assert chunk["payload"]["source_type"] == "web_search"
        assert chunk["payload"]["source_name"] == "Example result (example.com)"
        assert chunk["payload"]["source_url"] == "https://example.com/path"
        assert chunk["payload"]["chunk_text"] == "Useful content"
        assert chunk["payload"]["provider"] == "tavily"
        assert chunk["payload"]["fetched_at"] == "2026-08-06T00:00:00+00:00"
        assert chunk["payload"]["untrusted"] is True

    def test_stable_ids_and_truncates_untrusted_content(self):
        result = [{"title": "", "url": "https://example.com/a", "content": "x" * 10_000}]

        first = normalize_tavily_results(result, fetched_at="one", max_results=1)[0]
        second = normalize_tavily_results(result, fetched_at="two", max_results=1)[0]

        assert first["id"] == second["id"]
        assert len(first["payload"]["chunk_text"]) <= 2_000
        assert first["payload"]["source_name"] == "example.com"


class TestRouteAfterGradeWebSearch:
    @patch("app.agents.grade_evidence.get_settings")
    def test_routes_weak_at_max_to_web_search(self, mock_get_settings):
        mock_get_settings.return_value = _settings()
        state: AgentState = {"evidence_weak": True, "retrieve_pass": 2, "agent_mode": "research"}

        assert route_after_grade(state) == "web_search"

    @patch("app.agents.grade_evidence.get_settings")
    def test_disabled_or_missing_key_routes_to_synthesis(self, mock_get_settings):
        state: AgentState = {"evidence_weak": True, "retrieve_pass": 2, "agent_mode": "research"}
        mock_get_settings.return_value = _settings(rag_web_search_enabled=False)
        assert route_after_grade(state) == "synthesis"
        mock_get_settings.return_value = _settings(tavily_api_key="")
        assert route_after_grade(state) == "synthesis"

    @patch("app.agents.grade_evidence.get_settings")
    def test_strict_policy_never_routes_to_web_search(self, mock_get_settings):
        mock_get_settings.return_value = _settings()
        state: AgentState = {
            "evidence_weak": True,
            "retrieve_pass": 2,
            "agent_mode": "policy_compliance",
        }

        assert route_after_grade(state) == "synthesis"

    @patch("app.agents.grade_evidence.get_settings")
    def test_explicit_request_routes_strong_evidence_to_web_search(self, mock_get_settings):
        mock_get_settings.return_value = _settings()
        state: AgentState = {
            "evidence_weak": False,
            "retrieve_pass": 1,
            "agent_mode": "pipeline",
            "web_search_requested": True,
        }

        assert route_after_grade(state) == "web_search"

    @patch("app.agents.grade_evidence.get_settings")
    def test_explicit_request_routes_when_grading_disabled(self, mock_get_settings):
        mock_get_settings.return_value = _settings(rag_grade_evidence_enabled=False)
        state: AgentState = {
            "retrieve_pass": 1,
            "agent_mode": "pipeline",
            "web_search_requested": True,
        }

        assert route_after_grade(state) == "web_search"

    @patch("app.agents.grade_evidence.get_settings")
    def test_explicit_request_never_runs_web_search_twice(self, mock_get_settings):
        mock_get_settings.return_value = _settings()
        state: AgentState = {
            "evidence_weak": False,
            "retrieve_pass": 1,
            "agent_mode": "pipeline",
            "web_search_requested": True,
            "web_search_used": True,
        }

        assert route_after_grade(state) == "synthesis"


def test_route_after_web_search_preserves_synthesis_and_stops_errors():
    assert _route_after_web_search({"web_search_used": True}) == "synthesis"
    assert _route_after_web_search({"error_node": "web_search"}) == "end_on_error"


class TestWebSearchNode:
    @patch("app.agents.web_search.get_config")
    @patch("app.agents.web_search.get_settings")
    @patch("app.agents.web_search.httpx.Client")
    def test_merges_results_without_sending_history(self, mock_client_cls, mock_get_settings, mock_get_config):
        mock_get_settings.return_value = _settings()
        stream_queue: queue.Queue = queue.Queue()
        mock_get_config.return_value = {"configurable": {"stream_queue": stream_queue}}
        response = MagicMock()
        response.json.return_value = {
            "results": [
                {
                    "title": "Public docs",
                    "url": "https://docs.example.com/answer",
                    "content": "External evidence",
                    "score": 0.7,
                }
            ]
        }
        response.raise_for_status.return_value = None
        mock_client_cls.return_value.__enter__.return_value.post.return_value = response
        state: AgentState = {
            "message": "email me at person@example.com",
            "rewritten_query": "rewritten person@example.com",
            "chat_history": [{"role": "user", "content": "secret history"}],
            "retrieved_chunks": [
                {
                    "id": "kb-1",
                    "score": 0.2,
                    "payload": {"source_url": "https://docs.example.com/answer", "chunk_text": "KB"},
                }
            ],
            "agent_mode": "research",
        }

        result = web_search_node(state)

        post = mock_client_cls.return_value.__enter__.return_value.post
        sent = post.call_args.kwargs["json"]
        headers = post.call_args.kwargs["headers"]
        assert headers == {"Authorization": "Bearer test-key"}
        assert "api_key" not in sent
        assert sent["query"] == "rewritten [REDACTED]"
        assert "secret history" not in str(sent)
        assert result["web_search_used"] is True
        assert result["web_search_result_count"] == 0
        assert result["web_search_degraded"] is False
        assert len(result["retrieved_chunks"]) == 1
        event = stream_queue.get_nowait()
        assert event["event"] == "agent_step"
        assert event["step"] == "web_search"
        assert event["data"] == {"result_count": 0, "degraded": False}
        assert STATUS_MESSAGES["web_search"] == "Searching trusted public links…"

    @patch("app.agents.web_search.get_settings")
    @patch("app.agents.web_search.httpx.Client")
    def test_provider_failure_degrades_to_kb_only(self, mock_client_cls, mock_get_settings):
        mock_get_settings.return_value = _settings()
        mock_client_cls.return_value.__enter__.return_value.post.side_effect = httpx.TimeoutException("timeout")
        original = [{"id": "kb-1", "score": 0.2, "payload": {"chunk_text": "KB"}}]
        state: AgentState = {
            "message": "question",
            "retrieved_chunks": original,
            "agent_mode": "research",
        }

        result = web_search_node(state)

        assert result["retrieved_chunks"] == original
        assert result["web_search_used"] is True
        assert result["web_search_result_count"] == 0
        assert result["web_search_degraded"] is True
        assert "error_node" not in result

    @patch("app.agents.web_search.get_settings")
    @patch("app.agents.web_search.httpx.Client")
    def test_explicit_provider_failure_does_not_silently_fall_back(self, mock_client_cls, mock_get_settings):
        mock_get_settings.return_value = _settings()
        mock_client_cls.return_value.__enter__.return_value.post.side_effect = httpx.TimeoutException("timeout")
        state: AgentState = {
            "message": "question",
            "retrieved_chunks": [{"id": "kb-1", "score": 0.8, "payload": {"chunk_text": "KB"}}],
            "agent_mode": "pipeline",
            "web_search_requested": True,
        }

        with pytest.raises(httpx.TimeoutException):
            web_search_node(state)

    @patch("app.agents.web_search.get_settings")
    @patch("app.agents.web_search.httpx.Client")
    def test_empty_provider_results_degrade_to_kb_only(self, mock_client_cls, mock_get_settings):
        mock_get_settings.return_value = _settings()
        response = MagicMock()
        response.json.return_value = {"results": []}
        response.raise_for_status.return_value = None
        mock_client_cls.return_value.__enter__.return_value.post.return_value = response
        original = [{"id": "kb-1", "score": 0.2, "payload": {"chunk_text": "KB"}}]

        result = web_search_node({"message": "question", "retrieved_chunks": original, "agent_mode": "research"})

        assert result["retrieved_chunks"] == original
        assert result["web_search_degraded"] is True


def test_web_search_chunk_maps_to_valid_citation():
    chunks = normalize_tavily_results(
        [{"title": "Docs", "url": "https://example.com/docs", "content": "Evidence"}],
        fetched_at="2026-08-06T00:00:00+00:00",
        max_results=1,
    )
    evidence, lookup = _build_evidence_with_ids(chunks)

    citations = _build_citations_from_ids([evidence[0]["id"]], lookup, max_citations=1)

    assert citations[0]["source_type"] == "web_search"
    assert citations[0]["source_url"] == "https://example.com/docs"
    assert Citation.model_validate(citations[0]).source_type == "web_search"
