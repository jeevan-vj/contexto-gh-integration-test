# Contexto - AI Agent Guidelines

## Project Overview

Contexto is a multi-tenant RAG (Retrieval-Augmented Generation) support knowledge base system. It allows organizations to ingest documents, videos, and emails, then query them via an AI-powered chat interface.

## Problem Statement

Support and engineering teams drown in scattered knowledge — PDFs, specs, KT session notes, email threads, video transcripts, and source code — all siloed across different systems with no unified way to search or query them. This causes slow resolution times, inconsistent answers, knowledge loss, and painful onboarding.

**Contexto solves this** by providing an AI-powered, multi-tenant knowledge base that:

1. **Ingests heterogeneous sources** (documents, videos, emails, source code) into a vector database for semantic search
2. **Answers natural language questions with cited sources** via a LangGraph RAG pipeline (Gatekeeper → Retrieve → Synthesis)
3. **Enforces multi-tenant isolation** — each organization's data is walled off, with project-level organization
4. **Applies security guardrails** — PII redaction, tenant boundary enforcement, JWT auth, and document access validation

The sample use case is an e-commerce support team ("ShopMax") querying 14+ KB articles, KT sessions, and source code via natural language — getting grounded answers with source citations instead of manual document hunting.

> Full problem statement: [`docs/PROBLEM_STATEMENT.md`](docs/PROBLEM_STATEMENT.md)

## Architecture

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│   Frontend      │────▶│   Backend       │────▶│   Vector DB     │
│   (Next.js)     │     │   (FastAPI)     │     │   (Qdrant)      │
│   Port: 3000    │     │   Port: 8000    │     │   Port: 6333    │
└─────────────────┘     └─────────────────┘     └─────────────────┘
                               │
                               ▼
                        ┌─────────────────┐
                        │   LLM Provider  │
                        │ (OpenAI/Ollama) │
                        └─────────────────┘
```

## Directory Structure

```
Contexto/
├── backend/                 # FastAPI backend
│   ├── app/
│   │   ├── api/            # API routes (auth, chat, ingest, tenants, documents)
│   │   ├── agents/         # LangGraph agent nodes
│   │   ├── ingestion/      # Document/video/email processing
│   │   ├── models/         # SQLAlchemy models & Pydantic schemas
│   │   ├── security/       # Auth, guardrails, tenant isolation
│   │   └── storage/        # Document storage providers (local, S3, Azure, etc.)
│   ├── tests/              # Pytest test suite
│   ├── uploads/            # Local document storage (when storage_type=local)
│   └── alembic/            # Database migrations
├── frontend/               # Next.js frontend
│   └── src/
│       ├── app/            # App router pages
│       ├── components/     # React components
│       ├── hooks/          # Custom hooks
│       └── lib/            # Utilities
├── data/                   # Sample KB documents
└── docker-compose.yml      # Infrastructure services
```

## Key Technologies

- **Backend**: Python 3.11+, FastAPI, SQLAlchemy, LangChain, LangGraph
- **Frontend**: Next.js 15, React 19, TypeScript, Tailwind CSS, Zustand
- **Database**: PostgreSQL (users/tenants), Qdrant (vector embeddings)
- **LLM**: OpenAI GPT-4 or Ollama (local models)
- **Embeddings**: OpenAI text-embedding-3-small or Ollama nomic-embed-text

## Development Commands

### Backend
```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload --port 8000

# Run tests
pytest -v

# Run with coverage
pytest --cov=app --cov-report=html
```

### Frontend
```bash
cd frontend
npm install
npm run dev  # Port 3000
```

### Infrastructure
```bash
docker-compose up -d  # Starts Qdrant + PostgreSQL
```

## API Endpoints

### Authentication
- `POST /api/auth/register` - Register user with tenant
- `POST /api/auth/login` - Login, returns JWT
- `GET /api/auth/me` - Get current user

### Tenants & Projects
- `GET /api/tenants` - List user's tenants
- `POST /api/tenants/{id}/projects` - Create project
- `GET /api/tenants/{id}/projects` - List projects

### Ingestion
- `POST /api/ingest/documents` - Upload document (PDF, MD, TXT)
- `POST /api/ingest/videos` - Upload video transcript
- `POST /api/ingest/emails` - Upload email thread
- `GET /api/ingest/status/{job_id}` - Check ingestion status

### Chat
- `POST /api/chat` - Send message, returns SSE stream

### Documents
- `GET /api/documents/{tenant_id}/{project_id}/{filename}` - Serve stored document file (requires auth)

## Agent Graph (LangGraph)

```
START → Gatekeeper → [needs_clarification?]
                          │
              ┌───────────┴───────────┐
              ▼                       ▼
          Clarify                 Retrieve
              │                       │
              ▼                       ▼
             END                  Synthesis
                                      │
                                      ▼
                                     END
```

### Nodes
1. **Gatekeeper**: Validates query, checks if clarification needed
2. **Retrieve**: Vector search in Qdrant for relevant chunks
3. **Synthesis**: Generates answer with citations from retrieved context
4. **Clarify**: Returns clarification request to user

## Multi-Tenancy

- All data is tenant-isolated via `tenant_id` field
- Users can belong to multiple tenants
- Projects belong to tenants
- Vector chunks are filtered by tenant_id in Qdrant queries

## Environment Variables

```bash
# LLM Configuration
LLM_PROVIDER=openai          # or "ollama"
OPENAI_API_KEY=sk-xxx
OLLAMA_BASE_URL=http://localhost:11434

# Database
DATABASE_URL=postgresql://user:pass@localhost:5432/contexto
QDRANT_URL=http://localhost:6333

# Auth
JWT_SECRET_KEY=your-secret-key
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30

# Document Storage
STORAGE_TYPE=local           # "local" (future: "s3", "azure", "sharepoint")
LOCAL_STORAGE_DIR=./uploads  # Directory for local file storage

# Frontend
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

## Testing

### Backend Tests
```bash
cd backend
pytest tests/ -v

# Specific test file
pytest tests/test_api_auth.py -v

# With coverage
pytest --cov=app tests/
```

### E2E Test Script
```bash
cd backend
python scripts/e2e_test.py
```

## Common Tasks

### Adding a New API Endpoint
1. Create route in `backend/app/api/`
2. Add router to `backend/app/main.py`
3. Add Pydantic schemas in `backend/app/models/schemas.py`
4. Write tests in `backend/tests/`

### Adding a New Agent Node
1. Create node function in `backend/app/agents/`
2. Update state in `backend/app/agents/state.py`
3. Add node to graph in `backend/app/agents/graph.py`

### Ingesting New Document Types
1. Add parser in `backend/app/ingestion/`
2. Create API endpoint in `backend/app/api/ingest.py`
3. Update chunking logic in `backend/app/ingestion/common.py`

### Adding a New Storage Provider
1. Create provider class in `backend/app/storage/` implementing `DocumentStorage` base class
2. Implement `save()`, `delete()`, and `get_path()` methods
3. Add provider case in `backend/app/storage/__init__.py` `get_storage_provider()` factory
4. Add any new config settings to `backend/app/config.py`

Example storage provider structure:
```python
from app.storage.base import DocumentStorage

class S3Storage(DocumentStorage):
    def save(self, tenant_id, project_id, filename, file_path) -> str:
        # Upload to S3, return public URL
        pass
    
    def delete(self, tenant_id, project_id, filename) -> bool:
        # Delete from S3
        pass
    
    def get_path(self, tenant_id, project_id, filename) -> Path | None:
        # Return None for remote storage (or download to temp)
        pass
```

## Document Storage

Original uploaded documents are stored for later viewing via citations in chat responses.

### Storage Providers
- **Local** (`storage_type=local`): Files stored at `./uploads/{tenant_id}/{project_id}/{filename}`
- **S3** (future): AWS S3 or S3-compatible storage
- **Azure** (future): Azure Blob Storage
- **SharePoint** (future): Microsoft SharePoint

### How It Works
1. During ingestion, files are saved via `get_storage_provider().save()`
2. The returned URL is stored in vector DB metadata as `source_url`
3. Chat synthesis includes `source_url` in citations
4. Frontend citation cards link to the document URL
5. Documents are served via `GET /api/documents/{tenant_id}/{project_id}/{filename}` with tenant access validation

## Security Considerations

- All API endpoints require JWT authentication (except login/register)
- Tenant isolation enforced at API and database level
- Document access validated via `enforce_tenant_access()` before serving files
- PII redaction applied to chat responses
- Guardrails prevent tenant data leakage

## Troubleshooting

### Backend won't start
- Check `.env` file exists with required variables
- Verify Qdrant and PostgreSQL are running
- Check for missing dependencies: `pip install -e ".[dev]"`

### Chat returns empty response
- Verify documents are ingested for the tenant/project
- Check Qdrant has vectors: `curl http://localhost:6333/collections`
- Review backend logs for errors

### Frontend can't connect to backend
- Verify CORS settings in backend
- Check `NEXT_PUBLIC_API_BASE_URL` is correct
- Ensure backend is running on port 8000

## Sample Data

E-commerce KB documents are in `data/ecommerce-kb/`:
- Payment Gateway specs and known issues
- Order Management specs and known issues
- Inventory System specs and known issues
- Customer Portal specs and known issues
- KT sessions (Checkout Flow, Incident Response)

Test credentials: `support@shopmax.com` / `shopmax2024`
