# Contexto - Problem Statement

## The Problem

Support and engineering teams drown in scattered knowledge. Documentation lives in PDFs, specs, KT session notes, email threads, video transcripts, and source code — all siloed across different systems with no unified way to search or query them.

When a support agent or engineer needs an answer, they waste time digging through multiple sources manually, often missing relevant context entirely. This leads to:

- **Slow resolution times** — agents spend more time searching than solving
- **Inconsistent answers** — different agents find different subsets of information
- **Knowledge loss** — tribal knowledge trapped in people's heads or buried in old documents
- **Onboarding friction** — new team members have no single place to ramp up
- **No source attribution** — even when answers are found, tracing back to the authoritative source is painful

## The Solution

Contexto is a **multi-tenant, AI-powered knowledge base** that turns scattered organizational knowledge into an instantly queryable assistant with proper access controls and source attribution.

### Core Capabilities

1. **Heterogeneous knowledge ingestion** — documents (PDF, MD, TXT), video transcripts, emails, and source code are chunked, embedded, and stored in a vector database (Qdrant) for semantic search.

2. **Natural language Q&A with cited sources** — a LangGraph agent pipeline (Gatekeeper → Retrieve → Synthesis) performs RAG: retrieves the most relevant chunks via vector similarity, then synthesizes a grounded answer with inline citations linking back to original documents.

3. **Multi-tenant isolation** — each organization (tenant) has its own walled-off data. Users can only query and access documents belonging to tenants they're members of. Projects within tenants further organize the knowledge.

4. **Security guardrails** — PII redaction on responses, tenant boundary enforcement, JWT-based auth, and document access validation ensure data doesn't leak across organizational boundaries.

### How It Works

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│  Ingest      │     │  Store       │     │  Query       │
│              │     │              │     │              │
│  Documents   │────▶│  Chunk +     │────▶│  Semantic    │
│  Videos      │     │  Embed into  │     │  Search +    │
│  Emails      │     │  Qdrant      │     │  LLM Synth   │
│  Source Code │     │              │     │  w/ Citations │
└──────────────┘     └──────────────┘     └──────────────┘
```

1. **Ingest** — upload documents, videos, or emails via API
2. **Process** — files are parsed, chunked, and embedded into vector space
3. **Store** — chunks land in Qdrant (vectors) and original files are stored for later retrieval
4. **Query** — user asks a natural language question
5. **Retrieve** — vector similarity search finds the most relevant chunks
6. **Synthesize** — LLM generates a grounded answer citing specific sources
7. **Serve** — answer is streamed back with clickable citation links to original documents

## Sample Use Case

An e-commerce support team ("ShopMax") has KB articles covering:
- Payment gateway specs and known issues
- Order management specs and known issues
- Inventory system specs and known issues
- Customer portal specs and known issues
- KT sessions on checkout flows and incident response
- Actual source code for those systems

A support agent can ask:
> "Why are payments failing for orders over $500?"

And get a grounded answer citing the specific spec doc and known-issues list — rather than hunting through 14+ separate documents.

## Target Users

- **Support engineers** — get instant answers from internal KB without manual searching
- **Engineering teams** — query KT sessions, specs, and code documentation in natural language
- **Team leads** — ensure consistent, accurate answers across the team
- **New hires** — ramp up quickly by querying the full organizational knowledge base

## Success Metrics

- Reduced mean time to resolution (MTTR) for support tickets
- Higher answer accuracy and consistency across agents
- Faster onboarding for new team members
- Full audit trail via source citations on every answer
