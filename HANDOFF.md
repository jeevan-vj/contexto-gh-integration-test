# Project Status

Current branch: `main`

Current milestone: STAB-004 API key hardening shipped; value-prop demo still ready

Completion percentage: Demo ready locally; stability P1 STAB-004 done; CocoIndex staging GO still open

---

## Completed (this slice)

- **STAB-004 (2026-08-13):** API key create/list/revoke require curator/admin; `project_id` must belong to tenant; `DELETE /api/tenants/{id}/api-keys/{key_id}` revokes (`is_active=false`); project-scoped keys cannot widen via `X-Contexto-Project-Id` / body project mismatch (`resolve_tenant_project` → 403).
- **Value-prop proof (prior):** ShopMax Org Scenario seeded; see [`docs/eval/VALUE_PROP_DEMO.md`](docs/eval/VALUE_PROP_DEMO.md).
- **CI-IDX-1..3 (prior):** CocoIndex harden — code complete; staging GO pending.

---

## Verification (2026-08-13)

**Passed**

- `pytest tests/test_api_keys.py tests/test_openai_compat.py tests/test_api_chat_api_key.py -v` (19 passed)

**Not run**

- Full backend suite
- Staging CocoIndex `--mode staging` GO
- Live Microsoft sandbox sync

---

## Important decisions

- API key management uses the same minimum role as ingest (`INGEST_MINIMUM_ROLE` = curator), not admin-only.
- Project-scoped API keys: conflicting project header is a hard 403 (not silent clamp).
- ADR-0003 amended (prior): CocoIndex pilot remains dual-write shadow until signed GO.

---

## Next steps

1. **STAB-006** (P1): document path traversal + zip slip containment.
2. Or **STAB-007** (P1): real liveness/readiness checks.
3. Operator: CocoIndex staging GO per [`docs/indexing/COCOINDEX_PILOT_GONOGO.md`](docs/indexing/COCOINDEX_PILOT_GONOGO.md) — keep production pilot off.
4. Existing member-minted API keys remain valid until a curator/admin revokes them.

---

## Key files

- `backend/app/api/api_keys.py`
- `backend/app/api/deps_chat_auth.py`
- `backend/app/api/chat.py`
- `backend/tests/test_api_keys.py`
- `backend/tests/test_openai_compat.py`
- `backend/tests/test_api_chat_api_key.py`
- `docs/STABILITY_HARDENING_BACKLOG.md`

---

## Next recommended prompt

```
Implement STAB-006 (document path traversal + zip slip) with TDD: reject encoded/plain `..` and zip absolute/parent paths under tenant/project upload root; add regression tests in test_documents.py / test_api_ingest.py; keep safe nested paths working.
```
