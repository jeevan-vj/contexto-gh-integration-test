/** Pure helpers for LLM / index health banners (J2, J3). */

export type HealthProbe = {
  provider: string;
  ok: boolean;
  model?: string;
  dimension?: number;
  error?: string;
};

export type LlmStatusResponse = {
  rag_profile: string;
  rag_hybrid_search_enabled: boolean;
  rag_reranker_enabled: boolean;
  rag_kg_enabled: boolean;
  chat: HealthProbe;
  embedding: HealthProbe;
};

export type IndexMetadata = {
  tenant_id: number;
  indexed: boolean;
  index_embedding_provider?: string | null;
  index_embedding_model?: string | null;
  index_updated_at?: string | null;
  current_embedding_provider?: string;
  current_embedding_model?: string;
  mismatch: boolean;
};

export type BannerMessage = {
  variant: "info" | "warning" | "error";
  text: string;
};

export type LocalHealthCheckStatus = "ok" | "warn" | "fail";

export type LocalHealthCheck = {
  id: string;
  status: LocalHealthCheckStatus;
  title: string;
  message: string;
  fix?: string;
  details?: string;
};

export type LocalHealthResponse = {
  tenant_id: number;
  project_id: number | null;
  status: LocalHealthCheckStatus;
  generated_at: string;
  checks: LocalHealthCheck[];
};

export function formatIndexBannerMessage(meta: IndexMetadata): BannerMessage | null {
  if (!meta.indexed || !meta.index_embedding_model) {
    return null;
  }

  const indexModel = meta.index_embedding_model;
  const currentModel = meta.current_embedding_model ?? "unknown";

  if (meta.mismatch) {
    return {
      variant: "warning",
      text: `Search index was built with ${indexModel}, but queries use ${currentModel}. Re-ingest documents after changing embedding settings.`,
    };
  }

  return {
    variant: "info",
    text: `Search index uses embedding model ${indexModel}.`,
  };
}

export function getLlmHealthAlerts(status: LlmStatusResponse): BannerMessage[] {
  const alerts: BannerMessage[] = [];

  if (!status.chat.ok) {
    const detail = status.chat.error ? `: ${status.chat.error}` : "";
    alerts.push({
      variant: "error",
      text: `Chat provider (${status.chat.provider}) is unavailable${detail}.`,
    });
  }

  if (!status.embedding.ok) {
    const detail = status.embedding.error ? `: ${status.embedding.error}` : "";
    alerts.push({
      variant: "error",
      text: `Embedding provider (${status.embedding.provider}) is unavailable${detail}. Retrieval may fail.`,
    });
  }

  return alerts;
}

export function formatLocalHealthMessages(report: LocalHealthResponse): BannerMessage[] {
  return report.checks
    .filter((check) => check.status !== "ok")
    .map((check) => ({
      variant: check.status === "fail" ? "error" : "warning",
      text: check.fix ? `${check.message} Fix: ${check.fix}` : check.message,
    }));
}
