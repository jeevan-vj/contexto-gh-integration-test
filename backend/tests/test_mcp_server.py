"""Tests for the Contexto MCP server tools and resources."""

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from app.mcp_server import (
    ask_contexto,
    get_document_content,
    get_project_summary,
    get_tenants,
    list_documents,
    list_projects,
    search_knowledge,
    _format_rag_answer,
    _format_search_results,
)

EMBED_PATCH = "app.mcp_server.get_embeddings"
SEARCH_PATCH = "app.mcp_server.search_chunks"
SCROLL_PATCH = "app.mcp_server.search_chunks_by_source"
GRAPH_PATCH = "app.mcp_server.get_graph"
DB_PATCH = "app.mcp_server.SessionLocal"
SETTINGS_PATCH = "app.mcp_server.get_settings"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _mock_embeddings():
    m = MagicMock()
    m.embed_query.return_value = [0.1] * 1536
    return m


@pytest.fixture
def sample_search_results():
    return [
        {
            "id": "chunk-1",
            "score": 0.95,
            "payload": {
                "chunk_text": "Payment gateway retries after timeout.",
                "source_name": "payment-gateway-spec.md",
                "source_type": "document",
                "page": 3,
                "tenant_id": "1",
                "project_id": "1",
            },
        },
        {
            "id": "chunk-2",
            "score": 0.82,
            "payload": {
                "chunk_text": "KT session about checkout flow.",
                "source_name": "kt-checkout-flow.md",
                "source_type": "document",
                "tenant_id": "1",
                "project_id": "1",
            },
        },
    ]


@pytest.fixture
def sample_source_code_result():
    return [
        {
            "id": "sc-1",
            "score": 0.90,
            "payload": {
                "chunk_text": "def process_payment(amount):\n    return gateway.charge(amount)",
                "source_name": "payments.zip",
                "source_type": "source_code",
                "file_path": "src/payments/processor.py",
                "start_line": 10,
                "end_line": 12,
                "tenant_id": "1",
                "project_id": "1",
            },
        },
    ]


@pytest.fixture
def sample_scroll_results():
    return [
        {
            "id": "doc-c1",
            "payload": {
                "chunk_text": "First chunk of document content.",
                "source_name": "spec.md",
                "source_type": "document",
                "page": 1,
            },
        },
        {
            "id": "doc-c2",
            "payload": {
                "chunk_text": "Second chunk of document content.",
                "source_name": "spec.md",
                "source_type": "document",
                "page": 2,
            },
        },
    ]


def _mock_graph(final_answer: dict, **extra_state):
    mock_graph = MagicMock()
    state = {"final_answer": final_answer, **extra_state}
    mock_graph.invoke.return_value = state
    return mock_graph


# ---------------------------------------------------------------------------
# TestSearchKnowledge
# ---------------------------------------------------------------------------


class TestSearchKnowledge:
    @patch("app.mcp_server.verify_mcp_tenant_access")
    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_blocks_when_mcp_auth_fails(self, mock_embed, mock_search, mock_verify):
        mock_verify.return_value = "Error: invalid API key."
        result = await search_knowledge(query="test", tenant_id=1)
        assert "invalid API key" in result
        mock_search.assert_not_called()

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_returns_formatted_results(self, mock_embed, mock_search, sample_search_results):
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = sample_search_results

        result = await search_knowledge(query="payment timeout", tenant_id=1)

        assert "Search Results" in result
        assert "2 matches" in result
        assert "payment-gateway-spec.md" in result
        assert "kt-checkout-flow.md" in result
        assert "0.95" in result

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_passes_tenant_id_to_search(self, mock_embed, mock_search):
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = []

        await search_knowledge(query="test query", tenant_id=42)

        call_kwargs = mock_search.call_args[1]
        assert call_kwargs["tenant_id"] == 42

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_passes_project_id_when_provided(self, mock_embed, mock_search):
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = []

        await search_knowledge(query="test query", tenant_id=1, project_id=5)

        call_kwargs = mock_search.call_args[1]
        assert call_kwargs["project_id"] == 5

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_handles_no_results(self, mock_embed, mock_search):
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = []

        result = await search_knowledge(query="nonexistent topic", tenant_id=1)

        assert "No results found" in result

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_respects_custom_limit(self, mock_embed, mock_search):
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = []

        await search_knowledge(query="test", tenant_id=1, limit=3)

        call_kwargs = mock_search.call_args[1]
        assert call_kwargs["limit"] == 3

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    @patch(SETTINGS_PATCH)
    async def test_default_limit_from_settings(self, mock_settings, mock_embed, mock_search):
        mock_s = MagicMock()
        mock_s.rag_top_k = 15
        mock_settings.return_value = mock_s
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = []

        await search_knowledge(query="test", tenant_id=1, limit=None)

        call_kwargs = mock_search.call_args[1]
        assert call_kwargs["limit"] == 15

    async def test_empty_query_returns_error(self):
        result = await search_knowledge(query="", tenant_id=1)
        assert "Error" in result
        assert "empty" in result.lower()

    async def test_whitespace_query_returns_error(self):
        result = await search_knowledge(query="   ", tenant_id=1)
        assert "Error" in result

    @patch(EMBED_PATCH)
    async def test_embedding_failure_returns_error(self, mock_embed):
        bad_embeddings = MagicMock()
        bad_embeddings.embed_query.side_effect = RuntimeError("API key invalid")
        mock_embed.return_value = bad_embeddings

        result = await search_knowledge(query="test", tenant_id=1)

        assert "Error" in result
        assert "embeddings" in result.lower()

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_qdrant_failure_returns_error(self, mock_embed, mock_search):
        mock_embed.return_value = _mock_embeddings()
        mock_search.side_effect = ConnectionError("Qdrant unreachable")

        result = await search_knowledge(query="test", tenant_id=1)

        assert "Error" in result
        assert "vector search failed" in result.lower()

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_source_code_result_includes_file_path(self, mock_embed, mock_search, sample_source_code_result):
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = sample_source_code_result

        result = await search_knowledge(query="process payment", tenant_id=1)

        assert "src/payments/processor.py" in result
        assert "lines 10" in result

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_special_characters_in_query(self, mock_embed, mock_search):
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = []

        result = await search_knowledge(query="error: 'NoneType' has no attribute <foo>", tenant_id=1)

        assert "No results found" in result


# ---------------------------------------------------------------------------
# TestAskContexto
# ---------------------------------------------------------------------------


class TestAskContexto:
    @patch(GRAPH_PATCH)
    async def test_returns_synthesized_answer(self, mock_compile):
        mock_compile.return_value = _mock_graph(
            final_answer={
                "answer": "OAuth2 is configured via the admin panel.",
                "confidence": 0.9,
                "citations": [
                    {"source_name": "auth.pdf", "source_type": "document", "snippet": "OAuth2 setup guide"},
                ],
            },
            needs_clarification=False,
        )

        result = await ask_contexto(query="How to configure auth?", tenant_id=1)

        assert "OAuth2 is configured" in result
        assert "90%" in result
        assert "auth.pdf" in result

    @patch(GRAPH_PATCH)
    async def test_handles_clarification_flow(self, mock_compile):
        mock_compile.return_value = _mock_graph(
            final_answer={
                "answer": "Can you clarify your question?",
                "confidence": 1.0,
                "citations": [],
            },
            needs_clarification=True,
        )

        result = await ask_contexto(query="hi", tenant_id=1)

        assert "clarify" in result.lower()

    @patch(GRAPH_PATCH)
    async def test_handles_insufficient_evidence(self, mock_compile):
        mock_compile.return_value = _mock_graph(
            final_answer={
                "answer": "I don't have enough information",
                "confidence": 0.0,
                "citations": [],
            },
        )

        result = await ask_contexto(query="What is quantum physics?", tenant_id=1)

        assert "don't have enough" in result.lower() or "0%" in result

    @patch(GRAPH_PATCH)
    async def test_passes_tenant_and_project(self, mock_compile):
        mock_graph = _mock_graph(
            final_answer={"answer": "Test", "confidence": 0.5, "citations": []},
        )
        mock_compile.return_value = mock_graph

        await ask_contexto(query="test question here please", tenant_id=7, project_id=3)

        invoke_args = mock_graph.invoke.call_args[0][0]
        assert invoke_args["tenant_id"] == 7
        assert invoke_args["project_id"] == 3

    async def test_empty_query_returns_error(self):
        result = await ask_contexto(query="", tenant_id=1)
        assert "Error" in result

    @patch(GRAPH_PATCH)
    async def test_graph_failure_returns_error(self, mock_compile):
        mock_graph = MagicMock()
        mock_graph.invoke.side_effect = RuntimeError("LLM provider down")
        mock_compile.return_value = mock_graph

        result = await ask_contexto(query="test question here please", tenant_id=1)

        assert "Error" in result
        assert "RAG pipeline failed" in result

    @patch(GRAPH_PATCH)
    async def test_includes_source_code_citations(self, mock_compile):
        mock_compile.return_value = _mock_graph(
            final_answer={
                "answer": "The bug is in processor.py",
                "confidence": 0.85,
                "citations": [
                    {
                        "source_name": "payments.zip",
                        "source_type": "source_code",
                        "snippet": "def process():",
                        "file_path": "src/processor.py",
                        "start_line": 10,
                        "end_line": 15,
                    },
                ],
            },
        )

        result = await ask_contexto(query="payment bug analysis", tenant_id=1)

        assert "src/processor.py" in result
        assert "lines 10" in result

    @patch(GRAPH_PATCH)
    async def test_empty_chat_history_passed(self, mock_compile):
        mock_graph = _mock_graph(
            final_answer={"answer": "OK", "confidence": 1.0, "citations": []},
        )
        mock_compile.return_value = mock_graph

        await ask_contexto(query="a valid question here", tenant_id=1)

        invoke_args = mock_graph.invoke.call_args[0][0]
        assert invoke_args["chat_history"] == []


# ---------------------------------------------------------------------------
# TestListProjects
# ---------------------------------------------------------------------------


class TestListProjects:
    @patch(DB_PATCH)
    async def test_returns_projects_for_tenant(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db

        mock_project = MagicMock()
        mock_project.name = "E-Commerce KB"
        mock_project.id = 1
        mock_db.scalars.return_value.all.return_value = [mock_project]

        result = await list_projects(tenant_id=1)

        assert "E-Commerce KB" in result
        assert "id: 1" in result

    @patch(DB_PATCH)
    async def test_returns_empty_for_no_projects(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.scalars.return_value.all.return_value = []

        result = await list_projects(tenant_id=99)

        assert "No projects found" in result

    @patch(DB_PATCH)
    async def test_returns_multiple_projects(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db

        p1, p2 = MagicMock(), MagicMock()
        p1.name, p1.id = "Project Alpha", 1
        p2.name, p2.id = "Project Beta", 2
        mock_db.scalars.return_value.all.return_value = [p1, p2]

        result = await list_projects(tenant_id=1)

        assert "Project Alpha" in result
        assert "Project Beta" in result

    @patch(DB_PATCH)
    async def test_closes_db_session(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.scalars.return_value.all.return_value = []

        await list_projects(tenant_id=1)

        mock_db.close.assert_called_once()

    @patch(DB_PATCH)
    async def test_closes_db_on_exception(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.scalars.side_effect = RuntimeError("DB down")

        with pytest.raises(RuntimeError):
            await list_projects(tenant_id=1)

        mock_db.close.assert_called_once()


# ---------------------------------------------------------------------------
# TestListDocuments
# ---------------------------------------------------------------------------


class TestListDocuments:
    @patch(DB_PATCH)
    async def test_returns_documents_for_tenant(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db

        job = MagicMock()
        job.source_name = "auth_guide.pdf"
        job.source_type = "document"
        job.status = "completed"
        job.project_id = 1
        job.created_at = datetime(2025, 6, 15, 10, 30)
        mock_db.scalars.return_value.all.return_value = [job]

        result = await list_documents(tenant_id=1)

        assert "auth_guide.pdf" in result
        assert "document" in result
        assert "completed" in result
        assert "2025-06-15" in result

    @patch(DB_PATCH)
    async def test_returns_empty_when_no_documents(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.scalars.return_value.all.return_value = []

        result = await list_documents(tenant_id=1)

        assert "No documents found" in result

    @patch(DB_PATCH)
    async def test_scoped_message_for_project_filter(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.scalars.return_value.all.return_value = []

        result = await list_documents(tenant_id=1, project_id=5)

        assert "project 5" in result

    @patch(DB_PATCH)
    async def test_includes_all_source_types(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db

        jobs = []
        for stype in ["document", "video", "email", "source_code"]:
            j = MagicMock()
            j.source_name = f"test.{stype}"
            j.source_type = stype
            j.status = "completed"
            j.project_id = 1
            j.created_at = datetime(2025, 1, 1)
            jobs.append(j)
        mock_db.scalars.return_value.all.return_value = jobs

        result = await list_documents(tenant_id=1)

        for stype in ["document", "video", "email", "source_code"]:
            assert stype in result

    @patch(DB_PATCH)
    async def test_closes_db_session(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.scalars.return_value.all.return_value = []

        await list_documents(tenant_id=1)

        mock_db.close.assert_called_once()


# ---------------------------------------------------------------------------
# TestGetDocumentContent
# ---------------------------------------------------------------------------


class TestGetDocumentContent:
    @patch(SCROLL_PATCH)
    async def test_returns_chunks_for_document(self, mock_scroll, sample_scroll_results):
        mock_scroll.return_value = sample_scroll_results

        result = await get_document_content(tenant_id=1, source_name="spec.md")

        assert "Content: spec.md" in result
        assert "Chunk 1" in result
        assert "Chunk 2" in result
        assert "First chunk" in result
        assert "Second chunk" in result

    @patch(SCROLL_PATCH)
    async def test_passes_tenant_id_filter(self, mock_scroll):
        mock_scroll.return_value = []

        await get_document_content(tenant_id=42, source_name="doc.pdf")

        call_kwargs = mock_scroll.call_args[1]
        assert call_kwargs["tenant_id"] == 42

    @patch(SCROLL_PATCH)
    async def test_passes_project_id_when_provided(self, mock_scroll):
        mock_scroll.return_value = []

        await get_document_content(tenant_id=1, source_name="doc.pdf", project_id=7)

        call_kwargs = mock_scroll.call_args[1]
        assert call_kwargs["project_id"] == 7

    @patch(SCROLL_PATCH)
    async def test_handles_nonexistent_document(self, mock_scroll):
        mock_scroll.return_value = []

        result = await get_document_content(tenant_id=1, source_name="nonexistent.pdf")

        assert "No chunks found" in result

    async def test_empty_source_name_returns_error(self):
        result = await get_document_content(tenant_id=1, source_name="")

        assert "Error" in result
        assert "empty" in result.lower()

    async def test_whitespace_source_name_returns_error(self):
        result = await get_document_content(tenant_id=1, source_name="   ")

        assert "Error" in result

    @patch(SCROLL_PATCH)
    async def test_qdrant_failure_returns_error(self, mock_scroll):
        mock_scroll.side_effect = ConnectionError("Qdrant down")

        result = await get_document_content(tenant_id=1, source_name="spec.md")

        assert "Error" in result

    @patch(SCROLL_PATCH)
    async def test_includes_page_numbers(self, mock_scroll, sample_scroll_results):
        mock_scroll.return_value = sample_scroll_results

        result = await get_document_content(tenant_id=1, source_name="spec.md")

        assert "page 1" in result
        assert "page 2" in result

    @patch(SCROLL_PATCH)
    async def test_includes_file_path_for_source_code(self, mock_scroll):
        mock_scroll.return_value = [
            {
                "id": "sc-1",
                "payload": {
                    "chunk_text": "def main():\n    pass",
                    "source_name": "repo.zip",
                    "source_type": "source_code",
                    "file_path": "src/main.py",
                },
            },
        ]

        result = await get_document_content(tenant_id=1, source_name="repo.zip")

        assert "src/main.py" in result


# ---------------------------------------------------------------------------
# TestResources
# ---------------------------------------------------------------------------


class TestGetTenantsResource:
    @patch(DB_PATCH)
    async def test_returns_tenants_with_projects(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db

        tenant = MagicMock()
        tenant.name = "ShopMax"
        tenant.id = 1

        project = MagicMock()
        project.name = "E-Commerce KB"
        project.id = 10
        tenant.projects = [project]

        mock_db.scalars.return_value.all.return_value = [tenant]

        result = await get_tenants()

        assert "ShopMax" in result
        assert "id: 1" in result
        assert "E-Commerce KB" in result
        assert "id: 10" in result

    @patch(DB_PATCH)
    async def test_handles_tenant_with_no_projects(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db

        tenant = MagicMock()
        tenant.name = "Empty Corp"
        tenant.id = 2
        tenant.projects = []

        mock_db.scalars.return_value.all.return_value = [tenant]

        result = await get_tenants()

        assert "Empty Corp" in result
        assert "no projects" in result.lower()

    @patch(DB_PATCH)
    async def test_handles_no_tenants(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.scalars.return_value.all.return_value = []

        result = await get_tenants()

        assert "No tenants found" in result

    @patch(DB_PATCH)
    async def test_closes_db_session(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.scalars.return_value.all.return_value = []

        await get_tenants()

        mock_db.close.assert_called_once()

    @patch(DB_PATCH)
    async def test_multiple_tenants_listed(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db

        t1 = MagicMock()
        t1.name, t1.id, t1.projects = "Acme", 1, []
        t2 = MagicMock()
        t2.name, t2.id, t2.projects = "Beta", 2, []
        mock_db.scalars.return_value.all.return_value = [t1, t2]

        result = await get_tenants()

        assert "Acme" in result
        assert "Beta" in result


class TestGetProjectSummaryResource:
    @patch(DB_PATCH)
    async def test_returns_source_counts(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.execute.return_value.all.return_value = [
            ("document", 5),
            ("video", 2),
            ("email", 3),
        ]

        result = await get_project_summary(tenant_id=1, project_id=1)

        assert "document" in result
        assert "5" in result
        assert "video" in result
        assert "2" in result
        assert "email" in result

    @patch(DB_PATCH)
    async def test_handles_empty_project(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.execute.return_value.all.return_value = []

        result = await get_project_summary(tenant_id=1, project_id=99)

        assert "No ingested sources" in result

    @patch(DB_PATCH)
    async def test_closes_db_session(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.execute.return_value.all.return_value = []

        await get_project_summary(tenant_id=1, project_id=1)

        mock_db.close.assert_called_once()

    @patch(DB_PATCH)
    async def test_includes_source_code_type(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.execute.return_value.all.return_value = [
            ("source_code", 10),
        ]

        result = await get_project_summary(tenant_id=1, project_id=1)

        assert "source_code" in result
        assert "10" in result


# ---------------------------------------------------------------------------
# TestFormatHelpers
# ---------------------------------------------------------------------------


class TestFormatSearchResults:
    def test_formats_basic_results(self):
        results = [
            {
                "score": 0.92,
                "payload": {
                    "chunk_text": "Some content here.",
                    "source_name": "doc.pdf",
                    "source_type": "document",
                },
            },
        ]
        output = _format_search_results(results)

        assert "1 matches" in output
        assert "doc.pdf" in output
        assert "0.92" in output
        assert "Some content here." in output

    def test_includes_page_for_documents(self):
        results = [
            {
                "score": 0.8,
                "payload": {
                    "chunk_text": "Content",
                    "source_name": "spec.pdf",
                    "source_type": "document",
                    "page": 7,
                },
            },
        ]
        output = _format_search_results(results)
        assert "Page: 7" in output

    def test_includes_file_path_for_source_code(self):
        results = [
            {
                "score": 0.85,
                "payload": {
                    "chunk_text": "def foo(): pass",
                    "source_name": "repo.zip",
                    "source_type": "source_code",
                    "file_path": "src/foo.py",
                    "start_line": 1,
                    "end_line": 5,
                },
            },
        ]
        output = _format_search_results(results)
        assert "`src/foo.py`" in output
        assert "lines 1" in output

    def test_handles_multiple_results(self):
        results = [
            {"score": 0.9, "payload": {"chunk_text": "A", "source_name": "a.pdf", "source_type": "document"}},
            {"score": 0.8, "payload": {"chunk_text": "B", "source_name": "b.pdf", "source_type": "document"}},
            {"score": 0.7, "payload": {"chunk_text": "C", "source_name": "c.pdf", "source_type": "document"}},
        ]
        output = _format_search_results(results)
        assert "3 matches" in output
        assert "### 1." in output
        assert "### 2." in output
        assert "### 3." in output


class TestFormatRagAnswer:
    def test_formats_answer_with_citations(self):
        answer = {
            "answer": "The fix is to add a retry.",
            "confidence": 0.85,
            "citations": [
                {"source_name": "spec.md", "source_type": "document", "snippet": "Retry logic"},
            ],
        }
        output = _format_rag_answer(answer)

        assert "The fix is to add a retry." in output
        assert "85%" in output
        assert "spec.md" in output
        assert "Retry logic" in output

    def test_formats_answer_without_citations(self):
        answer = {
            "answer": "No info available.",
            "confidence": 0.0,
            "citations": [],
        }
        output = _format_rag_answer(answer)

        assert "No info available." in output
        assert "0%" in output
        assert "Citations" not in output

    def test_formats_source_code_citation(self):
        answer = {
            "answer": "Bug in processor.py",
            "confidence": 0.9,
            "citations": [
                {
                    "source_name": "repo.zip",
                    "source_type": "source_code",
                    "snippet": "def process():",
                    "file_path": "src/processor.py",
                    "start_line": 10,
                    "end_line": 20,
                },
            ],
        }
        output = _format_rag_answer(answer)

        assert "`src/processor.py`" in output
        assert "lines 10" in output

    def test_handles_missing_answer_key(self):
        output = _format_rag_answer({})
        assert "No answer generated" in output

    def test_truncates_long_snippets(self):
        answer = {
            "answer": "Test",
            "confidence": 0.5,
            "citations": [
                {"source_name": "doc.pdf", "source_type": "document", "snippet": "x" * 500},
            ],
        }
        output = _format_rag_answer(answer)
        assert len(output) < len("x" * 500) + 200


# ---------------------------------------------------------------------------
# Edge Cases (cross-cutting)
# ---------------------------------------------------------------------------


class TestEdgeCases:
    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_very_long_query_does_not_crash(self, mock_embed, mock_search):
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = []

        result = await search_knowledge(query="x" * 10000, tenant_id=1)

        assert "No results found" in result

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_unicode_query_works(self, mock_embed, mock_search):
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = []

        result = await search_knowledge(query="エラーハンドリング 日本語", tenant_id=1)

        assert "No results found" in result

    @patch(SCROLL_PATCH)
    async def test_cross_tenant_isolation_on_document_content(self, mock_scroll):
        """Verify tenant_id is always forwarded to prevent cross-tenant leakage."""
        mock_scroll.return_value = []

        await get_document_content(tenant_id=42, source_name="secret.pdf")

        call_kwargs = mock_scroll.call_args[1]
        assert call_kwargs["tenant_id"] == 42

    @patch(GRAPH_PATCH)
    async def test_ask_contexto_strips_whitespace(self, mock_compile):
        mock_graph = _mock_graph(
            final_answer={"answer": "OK", "confidence": 1.0, "citations": []},
        )
        mock_compile.return_value = mock_graph

        await ask_contexto(query="  test query here  ", tenant_id=1)

        invoke_args = mock_graph.invoke.call_args[0][0]
        assert invoke_args["message"] == "test query here"

    @patch(DB_PATCH)
    async def test_list_projects_db_failure(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.scalars.side_effect = ConnectionError("DB unreachable")

        with pytest.raises(ConnectionError):
            await list_projects(tenant_id=1)

        mock_db.close.assert_called_once()

    @patch(DB_PATCH)
    async def test_list_documents_db_failure(self, mock_session_cls):
        mock_db = MagicMock()
        mock_session_cls.return_value = mock_db
        mock_db.scalars.side_effect = ConnectionError("DB unreachable")

        with pytest.raises(ConnectionError):
            await list_documents(tenant_id=1)

        mock_db.close.assert_called_once()

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_search_knowledge_strips_query_whitespace(self, mock_embed, mock_search):
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = []

        await search_knowledge(query="  payment  ", tenant_id=1)

        embed_call = mock_embed.return_value.embed_query.call_args[0][0]
        assert embed_call == "payment"

    @patch(SCROLL_PATCH)
    async def test_get_document_content_strips_source_name(self, mock_scroll):
        mock_scroll.return_value = []

        await get_document_content(tenant_id=1, source_name="  spec.md  ")

        call_kwargs = mock_scroll.call_args[1]
        assert call_kwargs["source_name"] == "spec.md"

    @patch(SEARCH_PATCH)
    @patch(EMBED_PATCH)
    async def test_search_with_no_project_id_passes_none(self, mock_embed, mock_search):
        mock_embed.return_value = _mock_embeddings()
        mock_search.return_value = []

        await search_knowledge(query="test", tenant_id=1)

        call_kwargs = mock_search.call_args[1]
        assert call_kwargs["project_id"] is None
