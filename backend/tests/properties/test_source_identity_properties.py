"""Source identity must be injective: two different sources never share a key or point ID."""

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from app.indexing.fingerprint import stable_chunk_point_id
from app.indexing.source_identity import SOURCE_CODE, UNKNOWN_PROVIDER, build_source_key

SOURCE_TYPES = ["document", "source_code", "github_issue", "github_pr", "jira_issue", "confluence_page", "email"]

identity_component = st.text(min_size=1, max_size=20).filter(lambda s: "|" not in s)
provider = st.none() | identity_component
path = st.text(min_size=1, max_size=40)


def _normalized(provider_value: str | None, repo: str, source_name: str) -> tuple[str, str, str]:
    return (provider_value or UNKNOWN_PROVIDER, repo, source_name)


@given(provider, identity_component, path, provider, identity_component, path)
def test_source_code_keys_are_injective(p1, r1, s1, p2, r2, s2):
    assume(_normalized(p1, r1, s1) != _normalized(p2, r2, s2))

    k1 = build_source_key(source_type=SOURCE_CODE, source_name=s1, repo=r1, repo_provider=p1)
    k2 = build_source_key(source_type=SOURCE_CODE, source_name=s2, repo=r2, repo_provider=p2)

    assert k1 != k2


@given(provider, identity_component, path)
def test_source_code_key_is_deterministic(p, r, s):
    first = build_source_key(source_type=SOURCE_CODE, source_name=s, repo=r, repo_provider=p)
    second = build_source_key(source_type=SOURCE_CODE, source_name=s, repo=r, repo_provider=p)

    assert first == second


@given(st.text(max_size=10), st.text(max_size=10), path)
def test_separator_in_repo_is_rejected(before, after, s):
    with pytest.raises(ValueError):
        build_source_key(source_type=SOURCE_CODE, source_name=s, repo=f"{before}|{after}", repo_provider="github.com")


@given(st.text(max_size=10), st.text(max_size=10), identity_component, path)
def test_separator_in_provider_is_rejected(before, after, r, s):
    with pytest.raises(ValueError):
        build_source_key(source_type=SOURCE_CODE, source_name=s, repo=r, repo_provider=f"{before}|{after}")


@given(st.sampled_from([t for t in SOURCE_TYPES if t != SOURCE_CODE]), path, st.none() | st.text(max_size=20))
def test_non_code_key_is_source_name(source_type, s, repo):
    assert build_source_key(source_type=source_type, source_name=s, repo=repo, repo_provider="github.com") == s


point_identity = st.tuples(
    st.integers(min_value=1, max_value=10_000),
    st.integers(min_value=1, max_value=10_000),
    st.sampled_from(SOURCE_TYPES),
    path,
    st.integers(min_value=0, max_value=10_000),
)


@given(point_identity, point_identity)
def test_point_ids_are_injective(a, b):
    assume(a != b)

    def point_id(identity: tuple[int, int, str, str, int]) -> str:
        tenant_id, project_id, source_type, source_key, chunk_index = identity
        return stable_chunk_point_id(
            tenant_id=tenant_id,
            project_id=project_id,
            source_type=source_type,
            source_name="display-name",
            chunk_index=chunk_index,
            source_key=source_key,
        )

    assert point_id(a) != point_id(b)
