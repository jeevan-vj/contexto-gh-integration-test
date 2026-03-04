# Proposal: AI-Powered Knowledge Management Solution for Multi-Customer Support

---

Hi [Manager's Name],

I wanted to share some thoughts on a challenge our team faces and a potential solution I've been working on.

## The Problem

Supporting multiple customers with different tech stacks and varying engagement levels creates a significant knowledge management challenge. Key pain points include:

- **Fragmented knowledge** - Critical information is scattered across KT videos, design documents, emails, and tribal knowledge
- **Inaccessible video content** - KT sessions contain valuable context, but scrubbing through hours of footage to find a specific answer is impractical
- **Sporadic engagement** - Some projects only require a few hours per week, making it difficult to retain context between sessions
- **Frequent onboarding** - New team members and project rotations mean we're constantly rebuilding knowledge from scratch
- **Learning by fire** - We often discover knowledge gaps only when an issue hits, then scramble to find answers

A recent example was with Auckland Council, where we were supporting a request but lacked the necessary knowledge. The customer indicated the answer was covered in a previous KT session, but realistically we can't watch hours of video every time an issue arises. Currently, we only build confidence through direct experience, which is inefficient.

## My Current Workaround

To address this personally, I've been:
1. Transcribing KT videos and converting all documents (Word, PDF) to markdown
2. Creating separate Cursor workspaces per customer with all relevant documentation
3. Using AI assistance to query this knowledge base on demand

This approach works but has limitations - no token tracking, manual setup per customer, and it's not easily shareable across the team.

## The Proposed Solution: Contexto

I've developed a proof-of-concept application called **Contexto** - a multi-tenant RAG (Retrieval-Augmented Generation) knowledge base that addresses these challenges:

| Feature | Benefit |
|---------|---------|
| **Multi-modal ingestion** | Processes documents, video transcripts, and emails into a searchable knowledge base |
| **Tenant isolation** | Each customer's knowledge is completely separated - switch context instantly |
| **AI-powered search** | Ask questions in natural language, get answers with citations to source documents and video timestamps |
| **Citation system** | Every answer links back to the original source, enabling verification |

## How It Would Help

Instead of watching a 2-hour KT video to find an answer, a developer could ask: *"How do we handle payment reconciliation failures in Auckland Council's system?"* and receive an immediate answer with citations like *"See KT session from March 2024 at 23:45"* with a clickable link.

## Technical Details

- Currently runs entirely locally using open-source models (Ollama) - nothing is shared externally
- Built with FastAPI (Python), Next.js, and Qdrant vector database
- Can be extended to Azure AI Foundry (same technology stack as Conver) if we want to deploy it more broadly

I understand Datacom may already be working on solutions in this space, and Conver exists for Datacom-specific documentation. However, Conver doesn't address our specific need for project-level knowledge management - the KT sessions, past incidents, and support documentation unique to each customer we support.

I'd be happy to demo this solution and discuss whether it could benefit the wider team or potentially be offered to our customers as a value-add service.

Let me know if you'd like to set up some time to discuss.

Thanks,
[Your Name]

---

## Appendix: Technical Implementation Details

*For those interested in the architecture and security considerations.*

### System Architecture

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

### Technology Stack

| Layer | Technology | Purpose |
|-------|------------|---------|
| **Frontend** | Next.js 15, React 19, TypeScript, Tailwind CSS | Modern responsive UI with streaming chat |
| **Backend** | Python 3.11+, FastAPI, SQLAlchemy | REST API, authentication, business logic |
| **Agent Framework** | LangChain, LangGraph | Orchestrates AI reasoning workflow |
| **Relational DB** | PostgreSQL | Users, tenants, projects, audit logs |
| **Vector DB** | Qdrant | Stores document embeddings for semantic search |
| **LLM (Local)** | Ollama (llama3, mistral, etc.) | Runs entirely on local machine |
| **LLM (Cloud)** | OpenAI GPT-4 / Azure OpenAI | Optional cloud deployment |
| **Embeddings** | OpenAI text-embedding-3-small or Ollama nomic-embed-text | Converts text to vectors |

### AI Agent Workflow (LangGraph)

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

| Node | Function |
|------|----------|
| **Gatekeeper** | Validates query, checks user permissions, determines if clarification needed |
| **Retrieve** | Performs vector similarity search filtered by tenant_id |
| **Synthesis** | Generates answer using retrieved context, adds citations |
| **Clarify** | Returns clarification request for ambiguous queries |

### Data Ingestion Pipeline

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   Upload     │────▶│   Parse      │────▶│   Chunk      │────▶│   Embed &    │
│   Document   │     │   Content    │     │   Text       │     │   Store      │
└──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
                                                                      │
Supported formats:                                                    ▼
• PDF, Markdown, TXT                                           ┌──────────────┐
• Video transcripts (with timestamps)                          │   Qdrant     │
• Email threads (.eml)                                         │   Vector DB  │
                                                               └──────────────┘
```

### Security Considerations

| Security Layer | Implementation |
|----------------|----------------|
| **Authentication** | JWT-based authentication with configurable expiry (OAuth2/Entra ID ready) |
| **Tenant Isolation** | **Mandatory** `tenant_id` filter on ALL vector database queries - primary defense against data leakage |
| **Authorization** | Users linked to specific tenants; cannot query other tenants' data |
| **Document Access Control** | `enforce_tenant_access()` validates permissions before serving any document |
| **Output Guardrails** | PII redaction applied to AI responses before display |
| **Cross-Tenant Protection** | Guardrails prevent accidental mention of other customers' data in responses |
| **Local Deployment Option** | Can run entirely on-premises with Ollama - no data leaves the network |

### Multi-Tenancy Model

```
┌─────────────────────────────────────────────────────────────────┐
│                        TENANT ISOLATION                          │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│   User: developer@datacom.com                                   │
│   Authorized Tenants: [Auckland Council, Retail Client]         │
│                                                                  │
│   ┌─────────────────────┐    ┌─────────────────────┐            │
│   │  Auckland Council   │    │   Retail Client     │            │
│   │  ─────────────────  │    │  ─────────────────  │            │
│   │  Project: Payments  │    │  Project: Inventory │            │
│   │  Project: Portal    │    │  Project: POS       │            │
│   │                     │    │                     │            │
│   │  📄 KT Videos       │    │  📄 Design Docs     │            │
│   │  📄 Runbooks        │    │  📄 API Specs       │            │
│   │  📄 Incident Logs   │    │  📄 Email Threads   │            │
│   └─────────────────────┘    └─────────────────────┘            │
│                                                                  │
│   Query: "How to fix payment timeout?"                          │
│   Context: Auckland Council selected                            │
│   Result: ONLY searches Auckland Council's documents            │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

### Deployment Options

| Option | Description | Data Location |
|--------|-------------|---------------|
| **Local (Current)** | Ollama + local Qdrant + local PostgreSQL | All data stays on developer machine |
| **Team Server** | Shared instance on internal server | Data on Datacom infrastructure |
| **Azure Cloud** | Azure OpenAI + Azure AI Search + Azure PostgreSQL | Azure tenant (Datacom controlled) |

### Storage Providers (Extensible)

| Provider | Status | Use Case |
|----------|--------|----------|
| Local filesystem | ✅ Implemented | Development, single-user |
| AWS S3 | 🔜 Planned | Team deployment |
| Azure Blob Storage | 🔜 Planned | Azure-native deployment |
| SharePoint | 🔜 Planned | Integration with existing document stores |

### API Endpoints Summary

```
Authentication:
  POST /api/auth/register    - Register user with tenant
  POST /api/auth/login       - Login, returns JWT
  GET  /api/auth/me          - Get current user

Tenants & Projects:
  GET  /api/tenants                      - List user's tenants
  POST /api/tenants/{id}/projects        - Create project
  GET  /api/tenants/{id}/projects        - List projects

Ingestion:
  POST /api/ingest/documents             - Upload document (PDF, MD, TXT)
  POST /api/ingest/videos                - Upload video transcript
  POST /api/ingest/emails                - Upload email thread
  GET  /api/ingest/status/{job_id}       - Check ingestion status

Chat:
  POST /api/chat                         - Send message (SSE streaming response)

Documents:
  GET  /api/documents/{tenant}/{project}/{file}  - Serve document (auth required)
```

---
