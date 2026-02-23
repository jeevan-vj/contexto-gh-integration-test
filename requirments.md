This structured breakdown is designed to be fed directly into an AI agent (like a coding assistant or a project planner) to serve as its "master instructions" for building the application.

---

## ## Project Overview: Multi-Tenant Agentic Support Knowledge Base

### ### 1. Problem Statement

Developers supporting multiple customers often face a "knowledge fragmentation" problem. Critical technical context is scattered across:

* Static **Design Documents** and **KB Articles**.
* Tribal knowledge shared in **Emails** and **Changelogs**.
* Visual/Audio context trapped in **Screen Recording KT (Knowledge Transfer) sessions**.

As a result, onboarding new developers is slow, and solving recurring issues is inefficient because developers cannot recall or find past resolutions across different customer environments.

### ### 2. The Solution

An AI-driven "Knowledge Concierge" that uses **Retrieval-Augmented Generation (RAG)** and a **Multi-Agent Orchestrator**.

* **Ingestion:** Processes multimodal data (Video, Text, Email) into a unified Vector Database.
* **Security:** Enforces strict **Tenant Isolation** so developers only see data relevant to the customer/project they are currently supporting.
* **Reasoning:** Uses agents to synthesize complex answers, citing specific documents and video timestamps as evidence.

---

## ## Implementation Task Breakdown

| Task ID | Workstream | Task Description | Deliverable |
| --- | --- | --- | --- |
| **T1.1** | **Backend** | Initialize Vector Database (Azure AI Search or Pinecone) with a schema supporting `tenant_id` and `project_id` metadata. | Vector DB Schema |
| **T1.2** | **Backend** | Create a Python ingestion script to process PDF/Markdown files with `RecursiveCharacterTextSplitter`. | `ingest_docs.py` |
| **T1.3** | **Backend** | Integrate **OpenAI Whisper** or **Azure Video Indexer** to transcribe KT recordings and index them with timestamps. | `ingest_video.py` |
| **T2.1** | **Agents** | Configure **Microsoft AutoGen** (or Agent Framework) with a "Retrieval Agent" that applies mandatory metadata filters. | `agent_retrieval.py` |
| **T2.2** | **Agents** | Create a "Synthesis Agent" with a system prompt to format answers into "Solution Cards" with citations. | `agent_synthesis.py` |
| **T2.3** | **Agents** | Implement a "Gatekeeper Agent" to validate user permissions and clarify ambiguous technical queries. | `agent_gatekeeper.py` |
| **T3.1** | **Frontend** | Build a **Next.js** dashboard with a persistent "Context Selector" for Customer and Project. | Global Context UI |
| **T3.2** | **Frontend** | Build a Chat Interface that supports **Streaming Responses** and visual Citation Cards. | Chat UI |
| **T4.1** | **Security** | Implement **OAuth2/Entra ID** authentication and link users to their authorized `tenant_ids`. | Auth Layer |
| **T4.2** | **Security** | Build an "Output Guardrail" to redact PII or unauthorized customer names before displaying the response. | Redaction Tool |

---

## ## Technical Specifications for the AI Agent

If you are giving this to an AI to implement, ensure it follows these "Rules of Engagement":

1. **Metadata Supremacy:** No query should ever be executed against the Vector Database without a `WHERE customer_id == X` filter. This is the primary defense against data leakage.
2. **Multimodal Mapping:** When processing videos, the "Searchable Text" must include a reference to the `start_time` so the UI can provide a clickable link to that specific moment in the video.
3. **Agentic Workflow:** * *Step 1:* Detect Intent & Context.
* *Step 2:* Retrieve relevant chunks (filtered by Tenant).
* *Step 3:* Fact-check the answer against the retrieved chunks (Synthesis).
* *Step 4:* Present to User with Source links.



