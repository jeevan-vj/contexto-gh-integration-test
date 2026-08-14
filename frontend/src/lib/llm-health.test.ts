import { describe, expect, it } from "vitest";

import {
  formatLocalHealthMessages,
  formatIndexBannerMessage,
  getLlmHealthAlerts,
  type IndexMetadata,
  type LocalHealthResponse,
  type LlmStatusResponse,
} from "./llm-health";

describe("formatIndexBannerMessage", () => {
  it("returns null when not indexed", () => {
    const meta: IndexMetadata = {
      tenant_id: 1,
      indexed: false,
      mismatch: false,
    };
    expect(formatIndexBannerMessage(meta)).toBeNull();
  });

  it("returns mismatch warning when models differ", () => {
    const meta: IndexMetadata = {
      tenant_id: 1,
      indexed: true,
      index_embedding_provider: "openai",
      index_embedding_model: "text-embedding-3-small",
      current_embedding_provider: "ollama",
      current_embedding_model: "nomic-embed-text",
      mismatch: true,
    };
    const msg = formatIndexBannerMessage(meta);
    expect(msg?.variant).toBe("warning");
    expect(msg?.text).toContain("text-embedding-3-small");
    expect(msg?.text).toContain("nomic-embed-text");
  });

  it("returns info when indexed and aligned", () => {
    const meta: IndexMetadata = {
      tenant_id: 1,
      indexed: true,
      index_embedding_model: "text-embedding-3-small",
      current_embedding_model: "text-embedding-3-small",
      mismatch: false,
    };
    const msg = formatIndexBannerMessage(meta);
    expect(msg?.variant).toBe("info");
    expect(msg?.text).toContain("text-embedding-3-small");
  });
});

describe("getLlmHealthAlerts", () => {
  it("flags unhealthy chat and embedding", () => {
    const status: LlmStatusResponse = {
      rag_profile: "staging",
      rag_hybrid_search_enabled: true,
      rag_reranker_enabled: true,
      rag_kg_enabled: true,
      chat: { provider: "openai", ok: false, model: "gpt-4o-mini", error: "timeout" },
      embedding: {
        provider: "openai",
        ok: false,
        model: "text-embedding-3-small",
        error: "401",
      },
    };
    const alerts = getLlmHealthAlerts(status);
    expect(alerts).toHaveLength(2);
    expect(alerts[0].variant).toBe("error");
    expect(alerts[1].text.toLowerCase()).toContain("embedding");
  });

  it("returns empty when both probes ok", () => {
    const status: LlmStatusResponse = {
      rag_profile: "production",
      rag_hybrid_search_enabled: true,
      rag_reranker_enabled: true,
      rag_kg_enabled: false,
      chat: { provider: "openai", ok: true, model: "gpt-4o-mini" },
      embedding: { provider: "openai", ok: true, model: "text-embedding-3-small", dimension: 1536 },
    };
    expect(getLlmHealthAlerts(status)).toEqual([]);
  });
});

describe("formatLocalHealthMessages", () => {
  it("returns warning and error messages for non-ok checks", () => {
    const report: LocalHealthResponse = {
      tenant_id: 1,
      project_id: 2,
      status: "fail",
      generated_at: "2026-07-15T00:00:00Z",
      checks: [
        {
          id: "database",
          status: "ok",
          title: "Database connectivity",
          message: "Database connection is healthy.",
        },
        {
          id: "indexed_chunks",
          status: "warn",
          title: "Indexed content availability",
          message: "No indexed chunks found for the selected scope.",
          fix: "Upload a document.",
        },
        {
          id: "chat_provider",
          status: "fail",
          title: "Chat provider",
          message: "ollama (llama3) is unavailable.",
          fix: "Start Ollama.",
        },
      ],
    };

    const messages = formatLocalHealthMessages(report);
    expect(messages).toHaveLength(2);
    expect(messages[0]).toEqual({
      variant: "warning",
      text: "No indexed chunks found for the selected scope. Fix: Upload a document.",
    });
    expect(messages[1]).toEqual({
      variant: "error",
      text: "ollama (llama3) is unavailable. Fix: Start Ollama.",
    });
  });

  it("returns empty list when all checks are ok", () => {
    const report: LocalHealthResponse = {
      tenant_id: 1,
      project_id: null,
      status: "ok",
      generated_at: "2026-07-15T00:00:00Z",
      checks: [
        {
          id: "database",
          status: "ok",
          title: "Database connectivity",
          message: "Database connection is healthy.",
        },
      ],
    };

    expect(formatLocalHealthMessages(report)).toEqual([]);
  });
});
