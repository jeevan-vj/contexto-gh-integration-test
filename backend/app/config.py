from functools import lru_cache
from typing import Literal

from pydantic import computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLM provider: "openai", "ollama", "anthropic", "azure_openai", "bedrock", "gemini", "groq", "generic_openai"
    llm_provider: str = "openai"
    embedding_provider: str = "openai"

    # OpenAI
    openai_api_key: str = ""
    openai_chat_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    openai_whisper_model: str = "whisper-1"

    # Ollama (local)
    ollama_base_url: str = "http://localhost:11434"
    ollama_chat_model: str = "llama3"
    ollama_embedding_model: str = "nomic-embed-text"

    # Anthropic
    anthropic_api_key: str = ""
    anthropic_chat_model: str = "claude-sonnet-4-20250514"

    # Azure OpenAI
    azure_openai_api_key: str = ""
    azure_openai_endpoint: str = ""
    azure_openai_api_version: str = "2024-12-01-preview"
    azure_openai_chat_deployment: str = ""
    azure_openai_embedding_deployment: str = ""
    azure_openai_embedding_model: str = "text-embedding-3-small"

    # AWS Bedrock
    aws_bedrock_region: str = "us-east-1"
    aws_bedrock_chat_model: str = "anthropic.claude-sonnet-4-20250514-v1:0"
    aws_bedrock_embedding_model: str = "amazon.titan-embed-text-v2:0"
    aws_bedrock_profile: str = ""

    # Google Gemini
    google_api_key: str = ""
    gemini_chat_model: str = "gemini-2.0-flash"
    gemini_embedding_model: str = "models/text-embedding-004"

    # Groq (chat only, no embeddings)
    groq_api_key: str = ""
    groq_chat_model: str = "llama-3.3-70b-versatile"

    # Generic OpenAI-compatible (LiteLLM, vLLM, Together, Fireworks, etc.)
    generic_openai_base_url: str = ""
    generic_openai_api_key: str = ""
    generic_openai_chat_model: str = ""
    generic_openai_embedding_model: str = ""

    jwt_secret_key: str = "change_me"
    jwt_algorithm: str = "HS256"
    jwt_expires_minutes: int = 480

    database_url: str = "sqlite+pysqlite:///./contexto.db"

    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "knowledge_chunks"
    log_level: str = "INFO"
    log_format: str = "json"

    storage_type: str = "local"
    local_storage_dir: str = "./uploads"

    backend_cors_origins_str: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Connector OAuth (shared)
    connector_encryption_key: str = ""  # Fernet key – generate via: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    connector_oauth_redirect_uri: str = "http://localhost:8000/api/connectors/oauth/callback"
    frontend_base_url: str = "http://localhost:3000"

    # GitHub Connector
    github_client_id: str = ""
    github_client_secret: str = ""
    github_webhook_secret: str = ""

    # Slack Connector
    slack_client_id: str = ""
    slack_client_secret: str = ""

    # Confluence Connector (OAuth 2.0 or API token)
    confluence_client_id: str = ""
    confluence_client_secret: str = ""

    # Jira Connector (OAuth 2.0 or API token)
    jira_client_id: str = ""
    jira_client_secret: str = ""
    jira_webhook_secret: str = ""

    # Azure DevOps Connector (reserved for future OAuth)
    azure_devops_client_id: str = ""
    azure_devops_client_secret: str = ""

    # SharePoint / Microsoft Graph (deployment fallback credentials)
    sharepoint_tenant_id: str = ""
    sharepoint_client_id: str = ""
    sharepoint_client_secret: str = ""

    # Microsoft 365 program feature flags
    m365_sharepoint_pages_enabled: bool = True
    m365_teams_enabled: bool = True
    m365_teams_notifications_enabled: bool = False
    m365_onenote_enabled: bool = True
    cocoindex_pilot_enabled: bool = False
    cocoindex_pilot_collection: str = "knowledge_chunks_cocoindex_pilot"
    cocoindex_pilot_strict: bool = False
    indexing_use_legacy_delete_before: bool = False

    # Celery / Redis (connector sync)
    celery_broker_url: str = "redis://localhost:6379/0"
    redis_url: str = "redis://localhost:6379/0"
    use_celery: bool = True
    sync_interval_hours: int = 6
    sync_scheduled_enabled: bool = True
    # Jira/Confluence: hours between complete snapshots that reconcile upstream deletions.
    # Override per instance with config["full_reconcile_interval_hours"]; 0 = every run.
    connector_full_reconcile_interval_hours: int = 24
    # Fetch pauses while an attempt has this many batches waiting for the connector_index queue.
    connector_max_pending_batches: int = 8
    connector_batch_poll_seconds: float = 2.0
    # Fetch fails (resumable) after this long with no index progress, freeing its worker slot.
    connector_batch_stall_seconds: float = 600.0
    # Scheduler (check_for_connector_runs, every 60s).
    connector_max_dispatch_per_tick: int = 25
    connector_fence_ttl_seconds: int = 3600
    # Shared request budget per credential across all workers (CF-5); 0 = unlimited.
    # Graph: per app per Entra tenant. Jira: per site base URL.
    connector_graph_requests_per_second: int = 8
    connector_jira_requests_per_second: int = 10
    connector_confluence_requests_per_second: int = 10

    # Feature flags
    app_env: Literal["local", "staging", "production"] = "local"
    auth_disabled: bool = False  # Set to True to disable auth for local dev
    agent_default_mode: str = "pipeline"
    policy_mode_strict: bool = True
    triage_min_question_words: int = 8

    # RAG profile: default | staging | production (see app/rag/profile.py)
    rag_profile: str = "default"

    # Chunking (unified across document + code ingest)
    rag_chunk_size: int = 900
    rag_chunk_overlap: int = 150
    rag_chunk_strategy: str = "recursive"  # recursive | sentence
    rag_parent_child_chunks_enabled: bool = False
    rag_parent_summary_max_chars: int = 280
    rag_contextual_retrieval_enabled: bool = False

    # Bounded agentic re-retrieve (A2)
    rag_grade_evidence_enabled: bool = False
    rag_llm_grade_enabled: bool = False
    rag_grade_score_threshold: float = 0.4
    rag_max_retrieve_passes: int = 2
    rag_web_search_enabled: bool = False
    tavily_api_key: str = ""
    rag_web_search_max_results: int = 3
    rag_web_search_timeout_seconds: float = 5.0
    rag_agent_tools_enabled: bool = False
    rag_max_tool_calls: int = 2
    rag_verify_enabled: bool = False
    rag_verify_faithfulness_threshold: float = 0.6
    rag_max_verify_passes: int = 1

    # MCP server (J5): require CONTEXTO_API_KEY env matching tenant_id on tools
    mcp_require_api_key: bool = False
    # MCP ingest (MCP-INGEST-1): max Markdown/plain-text payload size
    mcp_max_text_chars: int = 500_000

    # Platform (P3): per-tenant rate limits
    rate_limit_enabled: bool = True
    rate_limit_chat_per_minute: int = 30

    # Chat LLM client limits (STREAM-006). Streaming clients apply the timeout per read, so slow local
    # models with a long first-token wait may need a higher value.
    llm_request_timeout_seconds: float = 120.0
    llm_max_retries: int = 2

    # Chat SSE (STREAM-005): send ": ping" after this many idle seconds so proxies keep the stream open
    chat_sse_heartbeat_seconds: float = 15.0
    # /v1/chat/completions streaming (STREAM-007): "final" streams the verified done.answer;
    # "live" streams tokens as generated and marks verify retries with a separator chunk.
    chat_v1_stream_mode: Literal["final", "live"] = "final"
    # Durable turns (STREAM-004): assistant rows still "streaming" after this age read as "interrupted"
    chat_run_stale_seconds: int = 900
    chat_disconnect_grace_seconds: float = 30.0
    chat_run_log_ttl_seconds: int = 3600
    chat_run_log_backend: Literal["auto", "memory", "redis"] = "auto"

    # Async document ingest (E5)
    async_ingest_enabled: bool = False
    async_ingest_min_bytes: int = 2_000_000

    # Query planner (A3)
    rag_planner_enabled: bool = False
    rag_planner_max_queries: int = 3

    # Query embedding cache (E4)
    embedding_cache_enabled: bool = True
    embedding_cache_ttl_seconds: int = 300
    embedding_cache_max_entries: int = 512

    # OIDC / SSO (P5)
    oidc_enabled: bool = False
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = "http://localhost:8000/api/auth/oidc/callback"
    oidc_default_tenant_id: int | None = None
    oidc_scopes: str = "openid email profile"

    # Strict RAG configuration
    rag_score_threshold: float = 0.35
    rag_top_k: int = 8
    rag_max_citations: int = 5
    rag_allow_general_knowledge: bool = False
    rag_require_citation_for_claims: bool = True

    # Quality-gate retrieval: only expand query when initial results are weak
    rag_expansion_score_threshold: float = 0.6
    rag_expansion_min_chunks: int = 2

    # Token budget for synthesis prompt (~4 chars per token)
    rag_max_prompt_chars: int = 30000

    # Citation claim-check retry
    rag_synthesis_max_retries: int = 1

    # Hybrid search (dense + sparse BM25 via Qdrant)
    rag_hybrid_search_enabled: bool = False
    rag_sparse_model: str = "Qdrant/bm25"
    rag_dense_prefetch_limit: int = 20
    rag_sparse_prefetch_limit: int = 20

    # Knowledge Graph (Postgres LLM extract — keep separate from the context graph)
    rag_kg_enabled: bool = False
    kg_test_endpoint_enabled: bool = False  # Enables POST /api/ingest/trigger-kg-extraction for E2E testing
    kg_extract_max_chunks_per_source: int = 1  # Onyx: chunk 0 only
    kg_max_traversal_hops: int = 2
    kg_entity_types: str = "PERSON,ORGANIZATION,CONCEPT,PRODUCT,LOCATION,EVENT"

    # Incident context graph (rebuildable Neo4j projection)
    rag_context_graph_enabled: bool = False
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_username: str = "neo4j"
    neo4j_password: str = "contexto"
    neo4j_database: str = "neo4j"
    context_graph_query_timeout_seconds: int = 5
    context_graph_max_hops: int = 3
    context_graph_store: str = "neo4j"  # "neo4j" | "memory"

    # Re-ranking
    rag_reranker_enabled: bool = False
    rag_reranker_provider: str = "flashrank"  # "cohere" or "flashrank"
    cohere_api_key: str = ""
    rag_rerank_top_k: int = 8
    rag_rerank_candidate_multiplier: int = 3

    # Ranking controls (R7/R8) — post-retrieve diversity + source-type recency
    rag_diversity_caps_enabled: bool = False
    rag_diversity_max_per_source_name: int = 2
    rag_diversity_max_per_source_type: int = 4
    rag_recency_decay_enabled: bool = False
    # JSON object of source_type -> half-life days; merged onto defaults in ranking.py
    rag_recency_half_lives_json: str = ""

    @computed_field
    @property
    def backend_cors_origins(self) -> list[str]:
        return [part.strip() for part in self.backend_cors_origins_str.split(",") if part.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    from app.rag.profile import apply_rag_profile  # noqa: PLC0415

    return apply_rag_profile(Settings())
