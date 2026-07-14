"""TDD: contextual retrieval prefixes at ingest (C2)."""

from app.ingestion.contextual import (
    build_context_prefix,
    contextualize_for_embedding,
    infer_markdown_section,
)


class TestBuildContextPrefix:
    def test_document_and_type(self):
        prefix = build_context_prefix(
            source_name="payment-gateway.md",
            source_type="document",
            metadata={},
        )
        assert "payment-gateway.md" in prefix
        assert "document" in prefix.lower()

    def test_includes_page_and_section(self):
        prefix = build_context_prefix(
            source_name="spec.pdf",
            source_type="document",
            metadata={"section_title": "Known Issues"},
            page=3,
        )
        assert "Page: 3" in prefix
        assert "Known Issues" in prefix

    def test_source_code_lines(self):
        prefix = build_context_prefix(
            source_name="repo/src/auth.py",
            source_type="source_code",
            metadata={"file_path": "src/auth.py", "start_line": 10, "end_line": 42},
        )
        assert "src/auth.py" in prefix
        assert "Lines 10-42" in prefix


class TestContextualizeForEmbedding:
    def test_prepends_prefix(self):
        text = contextualize_for_embedding("Timeout after 30s.", "Document: a.md")
        assert text.startswith("Document: a.md")
        assert "Timeout after 30s." in text

    def test_empty_prefix_returns_raw(self):
        assert contextualize_for_embedding("body", "") == "body"


class TestInferMarkdownSection:
    def test_finds_heading_before_chunk(self):
        doc = "# Payment Gateway\n\n## Known Issues\n\nTimeout errors occur.\n\n## Config\n\nSet API key."
        section = infer_markdown_section(doc, "Timeout errors occur.")
        assert section == "Known Issues"

    def test_returns_none_when_no_heading(self):
        assert infer_markdown_section("plain text only", "plain text") is None
