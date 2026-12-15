"""Tenant scope helpers must never widen access, whatever the payloads look like."""

from collections import Counter

import pytest
from fastapi import HTTPException
from hypothesis import given
from hypothesis import strategies as st

from app.security.query_scope import balance_chunks_by_tenant, filter_chunks_to_authorized
from app.security.tenant import resolve_tenant_project

tenant_ids = st.integers(min_value=1, max_value=6)
raw_tenant = st.none() | tenant_ids | tenant_ids.map(str)
chunk = st.builds(
    lambda tid, cid, score: {"id": cid, "score": score, "payload": {} if tid is None else {"tenant_id": tid}},
    raw_tenant,
    st.text(alphabet="abcdef", max_size=3),
    st.floats(min_value=0, max_value=1),
)


@given(st.lists(chunk, max_size=30), st.sets(tenant_ids, min_size=1, max_size=4))
def test_filter_never_returns_foreign_tenant(chunks, allowed):
    allowed_str = {str(t) for t in allowed}

    result = filter_chunks_to_authorized(chunks, allowed)

    assert all(str(c["payload"]["tenant_id"]) in allowed_str for c in result)


@given(st.lists(chunk, max_size=30), st.sets(tenant_ids, min_size=2, max_size=4))
def test_multi_tenant_filter_drops_unlabeled_chunks(chunks, allowed):
    result = filter_chunks_to_authorized(chunks, allowed)

    unlabeled_ids = {id(c) for c in chunks if c["payload"].get("tenant_id") is None}
    assert not any(id(c) in unlabeled_ids for c in result)


@given(st.lists(chunk, max_size=30), st.sets(tenant_ids, min_size=1, max_size=4))
def test_filter_keeps_every_authorized_labeled_chunk_in_order(chunks, allowed):
    chunks = [{**c, "position": i} for i, c in enumerate(chunks)]
    allowed_str = {str(t) for t in allowed}
    labeled = {c["position"] for c in chunks if c["payload"].get("tenant_id") is not None}
    expected = [c["position"] for c in chunks if c["position"] in labeled and str(c["payload"]["tenant_id"]) in allowed_str]

    result = filter_chunks_to_authorized(chunks, allowed)

    assert [c["position"] for c in result if c["position"] in labeled] == expected


@given(st.lists(chunk, max_size=40), st.integers(min_value=-2, max_value=50))
def test_balance_selects_bounded_subset_without_duplicate_ids(chunks, limit):
    result = balance_chunks_by_tenant(chunks, limit=limit)
    input_identities = {id(c) for c in chunks}

    assert len(result) <= max(limit, 0)
    assert all(id(c) in input_identities for c in result)
    ids = [c["id"] for c in result if c["id"]]
    assert len(ids) == len(set(ids))


@given(st.sets(tenant_ids, min_size=2, max_size=4), st.integers(min_value=1, max_value=12))
def test_balance_is_fair_when_every_tenant_has_enough_chunks(tenants, limit):
    chunks = [
        {"id": f"{tid}-{n}", "score": 1.0 - n / 100, "payload": {"tenant_id": tid}}
        for tid in tenants
        for n in range(limit)
    ]

    result = balance_chunks_by_tenant(chunks, limit=limit)
    counts = Counter(c["payload"]["tenant_id"] for c in result)

    assert len(result) == limit
    assert max(counts.values()) - min(counts.get(t, 0) for t in tenants) <= 1


header = st.none() | tenant_ids
project = st.none() | st.integers(min_value=1, max_value=6)


@given(tenant_ids, project, header, project)
def test_api_key_principal_is_pinned_to_its_scope(key_tenant, key_project, tenant_header, project_header):
    principal = {"auth_type": "api_key", "api_key_tenant_id": key_tenant, "api_key_project_id": key_project}

    try:
        tenant, resolved_project = resolve_tenant_project(principal, tenant_header, project_header)
    except HTTPException as exc:
        assert exc.status_code == 403
        assert tenant_header not in (None, key_tenant) or (
            key_project is not None and project_header not in (None, key_project)
        )
        return

    assert tenant == key_tenant
    if key_project is not None:
        assert resolved_project == key_project


@given(st.lists(tenant_ids, max_size=4), header, project)
def test_jwt_principal_never_resolves_outside_membership(memberships, tenant_header, project_header):
    principal = {"auth_type": "jwt", "tenant_ids": memberships}

    if tenant_header is None:
        with pytest.raises(HTTPException) as missing:
            resolve_tenant_project(principal, tenant_header, project_header)
        assert missing.value.status_code == 400
        return

    if tenant_header not in memberships:
        with pytest.raises(HTTPException) as denied:
            resolve_tenant_project(principal, tenant_header, project_header)
        assert denied.value.status_code == 403
        return

    assert resolve_tenant_project(principal, tenant_header, project_header) == (tenant_header, project_header)
