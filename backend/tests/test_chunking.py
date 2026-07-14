"""TDD: sentence chunker (C5) and parent-child chunks (C3)."""

from app.ingestion.chunking import (
    chunk_text_recursive,
    chunk_text_sentence,
    expand_parent_child_chunks,
)


class TestSentenceChunker:
    def test_splits_on_sentences(self):
        text = "First sentence here. Second sentence follows. Third one ends."
        chunks = chunk_text_sentence(text, chunk_size=40, chunk_overlap=0)
        assert len(chunks) >= 2
        assert all(c.strip() for c in chunks)

    def test_respects_chunk_size(self):
        text = " ".join(["Word"] * 200) + ". Done."
        chunks = chunk_text_sentence(text, chunk_size=100, chunk_overlap=10)
        assert all(len(c) <= 120 for c in chunks)


class TestParentChildChunks:
    def test_disabled_returns_unchanged(self):
        chunks = [{"text": "detail one", "metadata": {}}]
        assert expand_parent_child_chunks(chunks, enabled=False) == chunks

    def test_adds_summary_per_detail(self):
        chunks = [{"text": "A" * 200, "metadata": {"section": "Pay"}}]
        expanded = expand_parent_child_chunks(chunks, enabled=True, summary_max_chars=80)
        assert len(expanded) == 2
        kinds = [c["metadata"]["chunk_kind"] for c in expanded]
        assert "detail" in kinds and "summary" in kinds
        summary = next(c for c in expanded if c["metadata"]["chunk_kind"] == "summary")
        assert summary["metadata"]["detail_index"] == 0
