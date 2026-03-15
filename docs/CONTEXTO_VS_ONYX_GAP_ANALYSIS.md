# Contexto vs Onyx: Gap Analysis and Improvement Plan

## Executive Summary

Contexto is a solid multi-tenant RAG support KB with LangGraph, hybrid search, and GitHub connector. Compared to Onyx (17.9k stars, enterprise-grade), Contexto has several gaps in document processing, connectors, auth, streaming, and infrastructure. This plan outlines what's missing, what's broken, and how to improve.

---

## 1. Feature Comparison Matrix

| Area | Contexto | Onyx |
|------|----------|------|
| **Vector DB** | Qdrant (dense + sparse RRF) | Vespa / OpenSearch |
| **Chunking** | Single RecursiveCharacterTextSplitter (900/150) | SentenceChunker, multipass, mini chunks, contextual RAG |
| **Document formats** | PDF, MD, TXT only | PDF, DOCX, PPTX, XLSX, HTML (Unstructured, markitdown) |
| **Connectors** | 1 implemented (GitHub); 5 in registry (Slack, Jira, Confluence, Notion, GDrive) | 40+ (Slack, Confluence, Notion, GDrive, Jira, etc.) |
| **Storage** | Local only | Local, S3, Azure, SharePoint |
| **Auth** | JWT only | JWT, OIDC, SAML, Google OAuth |
| **RBAC** | No | basic, curator, admin |
| **Chat streaming** | Simulated word-by-word (full answer first) | True token streaming via LiteLLM |
| **Agents** | Single LangGraph (Gatekeeper→Retrieve→Rerank→Synthesis) | Personas, Deep Research, Agent Search, tools |
| **MCP** | RAG knowledge base (external tools) | Full MCP server with agent tools |
| **Web search** | No | Google PSE, Exa, Serper, Firecrawl |
| **Knowledge graph** | No | Yes (Celery worker) |
| **Background jobs** | FastAPI BackgroundTasks | Celery (9 worker types) |
| **Error handling** | HTTPException | OnyxError + error codes |
| **Rate limiting** | No | Yes (auth + token limits) |

---

## 2. Critical Implementation Issues

### 2.0 GitHub Sync: Duplicate/Stale Chunks (FIXED)

**Issue:** Connector sync was upserting new chunks without deleting old ones. When an issue/PR/wiki was updated or a repo re-synced, old chunks remained in the index → duplicate and stale content.

**Fix (Onyx-style):**
- `delete_chunks_by_source()` before every upsert for issues, PRs, discussions, wiki, README
- `delete_chunks_by_repo()` before full source code sync to remove chunks from deleted/renamed files
- Added PR inline review comments (`/pulls/{n}/comments`) in addition to top-level reviews
- Source code chunks now include `repo` payload for repo-level filtering

---

### 2.1 Security: Unauthenticated Ingestion Status Endpoint

**File:** `backend/app/api/ingest.py` (lines 323–331)

```python
@router.get("/status/{job_id}", response_model=IngestionStatusOut)
def ingestion_status(job_id: int, db: Session = Depends(get_db)) -> IngestionStatusOut:
```

**Issue:** No `Depends(get_current_user)`. Anyone with a `job_id` (e.g. from logs or guessing) can check ingestion status for any tenant.

**Fix:** Add auth and tenant validation:

```python
def ingestion_status(
    job_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IngestionStatusOut:
    job = db.scalar(select(IngestionJob).where(IngestionJob.id == job_id))
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    enforce_tenant_access(job.tenant_id, current_user["tenant_ids"])
    ...
```

---

### 2.2 Chat Streaming: Simulated, Not Token Streaming

**File:** `backend/app/api/chat.py` (lines 155–177)

```python
for token in safe_answer.split(" "):
    payload = {"type": "token", "payload": {"text": token + " "}}
    yield f"data: {json.dumps(payload)}\n\n".encode("utf-8")
```

**Issue:** The full LLM response is generated first, then streamed word-by-word. Users wait for the entire answer before seeing anything. Onyx streams true tokens from the LLM.

**Fix:** Use LangChain streaming. In synthesis, `invoke` with `stream=True` and yield chunks as they arrive. Requires refactoring synthesis node to support streaming.

---

### 2.3 Connector Registry vs Implementation Mismatch

**File:** `backend/app/connectors/registry.py`

**Issue:** Slack, Jira, Confluence, Notion, Google Drive are in the registry but have no syncer implementations. Users can select them in the UI but cannot actually sync.

**Fix:** Either remove from registry until implemented, or add clear "Coming soon" badges in the UI and disable connect for unimplemented connectors.

---

## 3. Missing Features and Implementation Gaps

### 3.1 Document Processing

**Current:** PDF (PyMuPDF), MD, TXT only. `backend/app/ingestion/documents.py`

**Onyx:** Unstructured, markitdown for DOCX, PPTX, XLSX, HTML.

**Improvement:** Add DOCX, PPTX, XLSX support via `python-docx`, `python-pptx`, or Unstructured. Unstructured is the most robust for enterprise docs.

---

### 3.2 Chunking Strategy

**Current:** Single `RecursiveCharacterTextSplitter(chunk_size=900, chunk_overlap=150)`. `backend/app/ingestion/common.py`

**Onyx:** SentenceChunker (chonkie), token-aware, multipass (mini + large chunks), contextual RAG (doc/chunk summaries), metadata suffix, section-aware.

**Improvement:**

**Phase 1 (low effort):** Increase overlap and add `separators` for better structure:

```python
RecursiveCharacterTextSplitter(
    chunk_size=900,
    chunk_overlap=200,
    separators=["\n\n", "\n", ". ", " ", ""]
)
```

**Phase 2 (medium effort):** Token-aware chunking (e.g. `tiktoken` for OpenAI) to match embedding context limits.

**Phase 3 (high effort):** Multipass indexing (small + large chunks) for better recall at different granularities.

---

### 3.3 Storage Providers

**Current:** Local only. `backend/app/storage/__init__.py`

**Onyx:** S3, Azure Blob, SharePoint.

**Improvement:** Add S3 provider per AGENTS.md pattern. Use `boto3` for S3; store `s3://bucket/key` in metadata and serve via signed URLs or proxy.

---

### 3.4 Authentication

**Current:** JWT only. `backend/app/security/auth.py`

**Onyx:** OIDC, SAML, Google OAuth for SSO.

**Improvement:** Add OIDC provider (e.g. Auth0, Okta, Keycloak). Use `python-jose` or `authlib` for OIDC flow. Store `id_token` claims; map `sub` to user.

---

### 3.5 Background Job Processing

**Current:** FastAPI `BackgroundTasks` for sync. `backend/app/api/connectors.py`

**Onyx:** Celery with 9 worker types (docfetching, docprocessing, indexing, kg, etc.).

**Improvement:** For scale, add Celery or Redis Queue for:

- Ingestion (async document processing)
- Connector sync (decouple from HTTP)
- Future: KG, re-indexing

Start with `celery` + Redis for connector sync.

---

### 3.6 Web Search / External Knowledge

**Current:** None. RAG is strictly knowledge-base only.

**Onyx:** Google PSE, Exa, Serper, Firecrawl for agent search.

**Improvement:** Add optional web search tool:

- Integrate Serper or Tavily API
- Add agent node that decides when to use web search (e.g. insufficient KB evidence)
- Stream results into synthesis

---

### 3.7 Error Handling

**Current:** `HTTPException` with status and detail. No structured error codes.

**Onyx:** `OnyxError` with `error_code`, `detail`, `status_code_override`.

**Improvement:** Add `ContextoError`:

```python
class ContextoError(Exception):
    def __init__(self, error_code: str, detail: str, status_code: int = 500):
        self.error_code = error_code
        self.detail = detail
        self.status_code = status_code
```

Register global handler with `{"error_code": "...", "detail": "..."}`. Enables frontend to handle errors by code.

---

### 3.8 Rate Limiting

**Current:** None.

**Onyx:** Auth rate limiting, token rate limits.

**Improvement:** Add `slowapi` or custom middleware for:

- Login/register: 5 req/min per IP
- Chat: 60 req/min per user (configurable)

---

## 4. Architecture Diagram

```mermaid
flowchart TB
    subgraph Contexto [Contexto Current]
        C1[User] --> C2[JWT Auth]
        C2 --> C3[Chat API]
        C3 --> C4[LangGraph]
        C4 --> C5[Gatekeeper]
        C5 --> C6[Retrieve]
        C6 --> C7[Rerank]
        C7 --> C8[Synthesis]
        C8 --> C9[Simulated Stream]
        C10[Ingest] --> C11[RecursiveChunker]
        C11 --> C12[Qdrant]
    end

    subgraph Onyx [Onyx]
        O1[User] --> O2[OIDC/SAML/OAuth]
        O2 --> O3[Chat API]
        O3 --> O4[Personas/Agents]
        O4 --> O5[True Token Stream]
        O6[Connectors] --> O7[Celery Workers]
        O7 --> O8[Chunker]
        O8 --> O9[Vespa]
        O10[KG Worker] --> O9
    end
```

---

## 5. Prioritized Improvement Roadmap

| Priority | Item | Effort | Impact |
|----------|------|--------|--------|
| P0 | Fix unauthenticated ingestion status | Low | High (security) |
| P0 | True token streaming for chat | Medium | High (UX) |
| P1 | Add DOCX/PPTX support | Medium | Medium |
| P1 | Add S3 storage provider | Medium | Medium |
| P1 | Connector registry cleanup (hide unimplemented) | Low | Medium |
| P2 | Chunking improvements (overlap, separators) | Low | Medium |
| P2 | Structured error codes | Low | Low |
| P2 | Rate limiting | Low | Medium |
| P3 | OIDC/SSO | High | High (enterprise) |
| P3 | Celery for background jobs | High | High (scale) |
| P3 | Web search tool | Medium | Medium |
| P4 | Knowledge graph | Very High | High |
| P4 | More connectors (Slack, Confluence) | High | High |

---

## 6. What Contexto Does Well

- **Multi-tenant isolation:** Clear `enforce_tenant_access()` and tenant-scoped Qdrant filters
- **Hybrid search:** Dense + sparse (BM25) with RRF fusion — on par with Onyx
- **Reranking:** Optional Cohere/FlashRank
- **Query expansion:** LLM-based expansion when initial results are weak
- **PII redaction:** Guardrails for SSN, card numbers, tenant leaks
- **GitHub connector:** Robust OAuth, webhook, full sync with progress; delete-before-upsert for updates (Onyx-style); PR inline review comments; repo-level delete for source code re-sync
- **MCP server:** Exposes RAG to external tools (e.g. Cursor) — useful for developer workflows
- **LLM flexibility:** Supports 8+ providers (OpenAI, Anthropic, Ollama, etc.)

---

## 7. References

- [Onyx GitHub](https://github.com/onyx-dot-app/onyx)
- [Onyx Chunker](https://github.com/onyx-dot-app/onyx/blob/main/backend/onyx/indexing/chunker.py) — multipass, contextual RAG
- [Contexto AGENTS.md](../AGENTS.md) — project conventions
