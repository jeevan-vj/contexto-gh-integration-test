# Project Status

Current branch: `main`

Current milestone: STAB-006 path traversal + zip slip shipped

Completion percentage: Demo ready; STAB-004/006 done; R7/R8 done; CocoIndex staging GO still open

---

## Completed (this slice)

- **STAB-006 (2026-08-13):** Document path containment + zip slip rejection.
  - [`backend/app/storage/path_safety.py`](backend/app/storage/path_safety.py) — sanitize / resolve-under-root / `safe_extractall`
  - `LocalStorage` rejects absolute and `..` paths under tenant/project root
  - Document serve returns `400` on unsafe (incl. URL-decoded) paths
  - Source-code zip ingest validates members before extract
- **R7/R8 (prior):** Source diversity caps + source-type-aware recency decay
- **STAB-004 (prior):** API key RBAC / revoke / project validation

---

## Verification (2026-08-13)

**Passed**

- `pytest tests/test_documents.py tests/test_api_ingest.py::TestIngestSourceCodeZipSlip tests/test_api_ingest.py::TestIngestDocumentPathTraversal -v`

**Not run**

- Full backend suite
- Staging CocoIndex GO

---

## Important decisions

- Containment is resolve + `Path.is_relative_to` after rejecting absolute/`..` segments.
- Nested relative paths (`docs/guide.pdf`) remain allowed.
- HTTP clients collapse `/../` in URLs; plain `..` is covered via storage + direct handler tests; encoded forms covered via HTTP.

---

## Next steps

1. **STAB-007** (P1): real liveness/readiness checks.
2. Or **STAB-010** (P1): frontend route protection + auth error handling.
3. Operator: CocoIndex staging GO.

---

## Key files

- `backend/app/storage/path_safety.py`
- `backend/app/storage/local.py`
- `backend/app/api/documents.py`
- `backend/app/api/ingest.py`
- `backend/tests/test_documents.py`
- `backend/tests/test_api_ingest.py`
- `docs/STABILITY_HARDENING_BACKLOG.md`

---

## Next recommended prompt

```
Implement STAB-007 (liveness/readiness) with TDD: /health/live without deps; /health/ready checks Postgres, Qdrant, Redis/Celery (+ optional LLM); structured component results; reject insecure production config (JWT change_me / AUTH_DISABLED); tests in test_health.py.
```
