"""STREAM-002: streamed answer text gets the same redaction as the saved answer."""

from app.security.guardrails import redact_pii, redact_tenant_leaks
from app.security.stream_redactor import StreamRedactor


def _stream(chunks: list[str], names: list[str] | None = None) -> tuple[str, list[str]]:
    redactor = StreamRedactor(names or [])
    frames = [redactor.feed(chunk) for chunk in chunks]
    frames.append(redactor.flush())
    released = [frame for frame in frames if frame]
    return "".join(released), released


def _batch(text: str, names: list[str] | None = None) -> str:
    return redact_pii(redact_tenant_leaks(text, names or []))


class TestStreamRedactor:
    def test_masks_email_split_across_chunks(self):
        text, frames = _stream(["Contact jane.doe@", "shopmax.com for the ", "rollback runbook."])

        assert "jane.doe" not in text
        assert "shopmax.com" not in text
        assert "[REDACTED]" in text
        assert not any("@" in frame for frame in frames)

    def test_masks_card_number_with_spaces_split_across_chunks(self):
        text, _ = _stream(["Card on file 4111 1111 ", "1111 1111 was declined by the gateway."])

        assert "4111" not in text
        assert "[REDACTED]" in text

    def test_masks_forbidden_tenant_name_split_across_chunks(self):
        text, frames = _stream(["The fix came from Harbour ", "Bank's runbook last week."], ["Harbour Bank"])

        assert "harbour" not in text.lower()
        assert "[REDACTED_TENANT]" in text
        assert not any("Harbour" in frame for frame in frames)

    def test_concat_equals_batch_redaction(self):
        raw = (
            "Restart the worker, then email ops-lead@example.com. Card 4111-1111-1111-1111 was "
            "flagged. Harbour Bank saw the same issue. SSN 123-45-6789 appeared in the log."
        )
        names = ["Harbour Bank"]
        for size in (1, 2, 3, 5, 7, 11, 64, 500):
            chunks = [raw[i : i + size] for i in range(0, len(raw), size)]
            text, _ = _stream(chunks, names)
            assert text == _batch(raw, names), size

    def test_reset_discards_pending(self):
        redactor = StreamRedactor([])
        redactor.feed("first draft that will be replaced")
        redactor.reset()
        redactor.feed("Verified answer.")

        assert redactor.flush() == "Verified answer."
        assert redactor.emitted == "Verified answer."

    def test_holdback_releases_text_before_the_window(self):
        redactor = StreamRedactor([], holdback=16)
        released = redactor.feed("Restart the payment worker and drain the retry queue first.")

        assert released
        assert len("Restart the payment worker and drain the retry queue first.") - len(released) >= 16

    def test_holdback_covers_longest_tenant_name(self):
        long_name = "Northern Regional Health Services Trust Of Aotearoa New Zealand Limited"
        redactor = StreamRedactor([long_name])

        assert redactor.holdback > len(long_name)
