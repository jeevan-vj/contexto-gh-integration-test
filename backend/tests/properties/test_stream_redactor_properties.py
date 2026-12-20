"""Streamed redaction must not depend on where the provider splits its chunks."""

from hypothesis import given
from hypothesis import strategies as st

from app.security.guardrails import redact_pii, redact_tenant_leaks
from app.security.stream_redactor import StreamRedactor

TENANT = "Harbour Bank"

words = st.sampled_from(
    [
        "Restart",
        "the",
        "payment",
        "worker",
        "queue",
        "retry",
        "4111 1111 1111 1111",
        "4111-1111-1111-1111",
        "123-45-6789",
        "ops-lead@example.com",
        "jane.doe@shopmax.co.nz",
        TENANT,
        "harbour bank",
        "v7.2.4",
        "port 6379",
        "\n\n",
        "-",
    ]
)
texts = st.lists(words, min_size=1, max_size=40).map(" ".join)


def _split(text: str, cuts: list[int]) -> list[str]:
    points = sorted({c % (len(text) + 1) for c in cuts} | {0, len(text)})
    return [text[a:b] for a, b in zip(points, points[1:]) if b > a]


@given(texts, st.lists(st.integers(min_value=0), max_size=12), st.sampled_from([8, 16, 64]))
def test_streamed_redaction_equals_batch_for_any_split(text, cuts, holdback):
    redactor = StreamRedactor([TENANT], holdback=holdback)
    streamed = "".join(redactor.feed(chunk) for chunk in _split(text, cuts)) + redactor.flush()

    assert streamed == redact_pii(redact_tenant_leaks(text, [TENANT]))
