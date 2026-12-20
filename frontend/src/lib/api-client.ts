import { ApiError, safeErrorDetail } from "@/lib/api-error";
import { getToken, signOut } from "@/lib/auth";
import type { IndexMetadata, LlmStatusResponse, LocalHealthResponse } from "@/lib/llm-health";
import type {
  Automation,
  AutomationRun,
  AgentMode,
  AgentStep,
  Briefing,
  BriefingRun,
  BriefingType,
  ChatAttachment,
  Citation,
  ConnectorCatalogItem,
  ConnectorInstance,
  ConfluenceSpace,
  ExternalIdentity,
  ExternalIdentityProvider,
  GitHubRepo,
  JiraProject,
  MessageStatus,
  ModelOption,
  OneNoteSection,
  Project,
  SlackChannel,
  SyncLog,
  SyncStatus,
  TeamsChannel,
  Verification,
  ChatMessagesPage,
} from "@/types";

const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

export { ApiError, safeErrorDetail };

type UnauthorizedHandler = (error: ApiError) => void;

function defaultUnauthorizedHandler(error: ApiError) {
  void error;
  if (typeof window === "undefined" || window.location?.pathname === "/login") {
    return;
  }
  window.location.assign("/login");
}

let unauthorizedHandler: UnauthorizedHandler = defaultUnauthorizedHandler;

export function setUnauthorizedHandler(handler: UnauthorizedHandler) {
  unauthorizedHandler = handler;
}

export function resetUnauthorizedHandler() {
  unauthorizedHandler = defaultUnauthorizedHandler;
}

async function authorizedFetch(path: string, init?: RequestInit): Promise<Response> {
  const token = typeof window === "undefined" ? "" : getToken();
  const headers: HeadersInit = {
    ...(init?.headers || {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
  if (!(init?.body instanceof FormData)) {
    (headers as Record<string, string>)["Content-Type"] = "application/json";
  }

  const response = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers,
  });

  if (!response.ok) {
    const detail = safeErrorDetail(response.status, await response.text());
    const error = new ApiError(response.status, detail);
    if (response.status === 401) {
      signOut();
      unauthorizedHandler(error);
    }
    throw error;
  }
  return response;
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authorizedFetch(path, init);
  return response.json() as Promise<T>;
}

export async function apiFetchNoContent(path: string, init?: RequestInit): Promise<void> {
  await authorizedFetch(path, init);
}

export function getApiBaseUrl() {
  return baseUrl;
}

// Chat Session API
export interface ChatSession {
  id: number;
  scope_mode?: "scoped" | "all_authorized";
  tenant_id: number | null;
  project_id: number | null;
  title: string;
  is_resolved: boolean;
  in_memory: boolean;
  created_at: string;
  updated_at: string;
}

export interface ChatMessageDB {
  id: number;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  parent_message_id?: number | null;
  reply_count?: number;
  attachments?: ChatAttachment[];
  citations?: Citation[];
  confidence?: number | null;
  model_id?: string | null;
  agent_mode?: AgentMode | null;
  mode_summary?: Record<string, unknown> | null;
  agent_steps?: AgentStep[];
  verification?: Verification | null;
  context_graph_used?: boolean;
  context_graph_result_count?: number;
  context_graph_root_causes?: string[];
  context_graph_actions?: string[];
  answer_revised?: boolean;
  status?: MessageStatus;
  run_id?: string | null;
}

export interface ChatSessionDetail extends ChatSession {
  messages: ChatMessageDB[];
}

export async function createChatSession(
  tenantId?: number | null,
  projectId?: number | null,
  title?: string,
  scopeMode: "scoped" | "all_authorized" = "scoped"
): Promise<ChatSession> {
  const body =
    scopeMode === "all_authorized"
      ? {
          scope_mode: "all_authorized",
          tenant_id: null,
          project_id: null,
          title: title ?? "Generic Chat",
        }
      : {
          scope_mode: "scoped",
          tenant_id: tenantId,
          project_id: projectId ?? null,
          title: title ?? "New Chat",
        };

  return apiFetch<ChatSession>("/api/sessions", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function listChatSessions(
  tenantId?: number | null,
  projectId?: number | null,
  scopeMode: "scoped" | "all_authorized" = "scoped"
): Promise<ChatSession[]> {
  const params = new URLSearchParams();
  if (scopeMode === "all_authorized") {
    params.set("scope_mode", "all_authorized");
  } else {
    if (tenantId == null) {
      throw new Error("tenantId is required for scoped session listing");
    }
    params.set("tenant_id", String(tenantId));
    params.set("scope_mode", "scoped");
    if (projectId != null) {
      params.set("project_id", String(projectId));
    }
  }
  return apiFetch<ChatSession[]>(`/api/sessions?${params.toString()}`);
}

export async function getChatSession(sessionId: number): Promise<ChatSessionDetail> {
  return apiFetch<ChatSessionDetail>(`/api/sessions/${sessionId}`);
}

export async function listSessionMessages(
  sessionId: number,
  opts: { limit?: number; beforeId?: number | null; parentMessageId?: number | null } = {}
): Promise<ChatMessagesPage> {
  const params = new URLSearchParams();
  if (opts.limit != null) params.set("limit", String(opts.limit));
  if (opts.beforeId != null) params.set("before_id", String(opts.beforeId));
  if (opts.parentMessageId != null) {
    params.set("parent_message_id", String(opts.parentMessageId));
  }
  const query = params.toString();
  return apiFetch<ChatMessagesPage>(
    `/api/sessions/${sessionId}/messages${query ? `?${query}` : ""}`
  );
}

export async function updateChatSession(
  sessionId: number,
  payload: { title?: string; is_resolved?: boolean }
): Promise<ChatSession> {
  return apiFetch<ChatSession>(`/api/sessions/${sessionId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function cancelChatRun(runId: string): Promise<void> {
  await apiFetchNoContent(`/api/chat/runs/${encodeURIComponent(runId)}/cancel`, { method: "POST" });
}

export async function resolveSession(sessionId: number): Promise<ChatSession> {
  return updateChatSession(sessionId, { is_resolved: true });
}

export type SessionResolutionDraft = {
  session_id: number;
  tenant_id: number;
  project_id: number | null;
  problem: string;
  symptoms: unknown[];
  environment: string;
  root_causes: unknown[];
  fix_steps: unknown[];
  verification: Record<string, unknown> | null;
  issue_key: string;
  evidence_chunk_ids: string[];
  citations: Array<Record<string, unknown>>;
};

export type SessionResolutionApproval = {
  id: number;
  session_id: number | null;
  source_name: string;
  in_memory: boolean;
  external_issue_key: string;
};

export async function draftSessionResolution(sessionId: number): Promise<SessionResolutionDraft> {
  return apiFetch<SessionResolutionDraft>(`/api/incident-memory/sessions/${sessionId}/draft`, {
    method: "POST",
  });
}

export async function approveSessionResolution(
  sessionId: number,
  draft: Partial<SessionResolutionDraft>
): Promise<SessionResolutionApproval> {
  return apiFetch<SessionResolutionApproval>(`/api/incident-memory/sessions/${sessionId}/approve`, {
    method: "POST",
    body: JSON.stringify(draft),
  });
}

export async function deleteChatSession(sessionId: number): Promise<void> {
  return apiFetchNoContent(`/api/sessions/${sessionId}`, {
    method: "DELETE",
  });
}

export async function uploadChatAttachment(
  file: File,
  tenantId: number
): Promise<ChatAttachment> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("tenant_id", String(tenantId));

  return apiFetch<ChatAttachment>("/api/chat/upload", {
    method: "POST",
    body: formData,
  });
}

// ---------------------------------------------------------------------------
// Connector API
// ---------------------------------------------------------------------------

export async function fetchConnectorCatalog(
  category?: string,
  search?: string
): Promise<ConnectorCatalogItem[]> {
  const params = new URLSearchParams();
  if (category) params.set("category", category);
  if (search) params.set("search", search);
  const qs = params.toString();
  return apiFetch<ConnectorCatalogItem[]>(
    `/api/connectors/catalog${qs ? `?${qs}` : ""}`
  );
}

export async function fetchConnectorInstances(
  tenantId: number
): Promise<ConnectorInstance[]> {
  return apiFetch<ConnectorInstance[]>(
    `/api/connectors/instances?tenant_id=${tenantId}`
  );
}

export async function fetchConnectorInstance(
  instanceId: number
): Promise<ConnectorInstance> {
  return apiFetch<ConnectorInstance>(
    `/api/connectors/instances/${instanceId}`
  );
}

export async function createConnectorInstance(payload: {
  connector_id: string;
  tenant_id: number;
  project_id?: number | null;
  display_name?: string;
  token?: string;
  api_key?: string;
  credentials?: Record<string, unknown>;
  config?: Record<string, unknown>;
}): Promise<ConnectorInstance> {
  return apiFetch<ConnectorInstance>("/api/connectors/instances", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateConnectorInstance(
  instanceId: number,
  payload: {
    repos?: string[];
    source_types?: string[];
    channels?: string[];
    spaces?: string[];
    projects?: string[];
    sites?: string[];
    libraries?: string[];
    teams_channels?: TeamsChannel[];
    onenote_sections?: OneNoteSection[];
    organization?: string;
    base_url?: string;
    enabled?: boolean;
  }
): Promise<ConnectorInstance> {
  return apiFetch<ConnectorInstance>(
    `/api/connectors/instances/${instanceId}`,
    { method: "PATCH", body: JSON.stringify(payload) }
  );
}

export async function deleteConnectorInstance(
  instanceId: number
): Promise<void> {
  return apiFetchNoContent(`/api/connectors/instances/${instanceId}`, {
    method: "DELETE",
  });
}

export async function triggerConnectorSync(
  instanceId: number
): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(
    `/api/connectors/instances/${instanceId}/sync`,
    { method: "POST" }
  );
}

export async function cancelConnectorSync(
  instanceId: number
): Promise<{ status: "cancel_requested" | "canceled"; sync_log_id: number }> {
  return apiFetch<{ status: "cancel_requested" | "canceled"; sync_log_id: number }>(
    `/api/connectors/instances/${instanceId}/sync/cancel`,
    { method: "POST" }
  );
}

export async function fetchSyncLogs(instanceId: number): Promise<SyncLog[]> {
  return apiFetch<SyncLog[]>(
    `/api/connectors/instances/${instanceId}/logs`
  );
}

export async function fetchSyncStatus(instanceId: number): Promise<SyncStatus> {
  return apiFetch<SyncStatus>(
    `/api/connectors/instances/${instanceId}/status`
  );
}

export async function fetchGitHubRepos(
  instanceId: number
): Promise<GitHubRepo[]> {
  return apiFetch<GitHubRepo[]>(
    `/api/connectors/instances/${instanceId}/repos`
  );
}

export async function getConnectorOAuthUrl(
  connectorId: string,
  tenantId: number,
  projectId?: number | null
): Promise<{ authorize_url: string }> {
  const params = new URLSearchParams({ tenant_id: String(tenantId) });
  if (projectId != null) params.set("project_id", String(projectId));
  return apiFetch<{ authorize_url: string }>(
    `/api/connectors/oauth/${connectorId}/authorize?${params.toString()}`
  );
}

/** @deprecated Use getConnectorOAuthUrl("github", ...) */
export async function getGitHubOAuthUrl(
  tenantId: number,
  projectId?: number | null
): Promise<{ authorize_url: string }> {
  return getConnectorOAuthUrl("github", tenantId, projectId);
}

export async function fetchSlackChannels(
  instanceId: number
): Promise<SlackChannel[]> {
  return apiFetch<SlackChannel[]>(
    `/api/connectors/instances/${instanceId}/channels`
  );
}

export async function fetchConfluenceSpaces(
  instanceId: number
): Promise<ConfluenceSpace[]> {
  return apiFetch<ConfluenceSpace[]>(
    `/api/connectors/instances/${instanceId}/spaces`
  );
}

export async function fetchJiraProjects(
  instanceId: number
): Promise<JiraProject[]> {
  return apiFetch<JiraProject[]>(
    `/api/connectors/instances/${instanceId}/projects`
  );
}

export async function fetchTeamsChannels(
  instanceId: number
): Promise<TeamsChannel[]> {
  return apiFetch<TeamsChannel[]>(
    `/api/connectors/instances/${instanceId}/teams-channels`
  );
}

export async function fetchOneNoteSections(
  instanceId: number
): Promise<OneNoteSection[]> {
  return apiFetch<OneNoteSection[]>(
    `/api/connectors/instances/${instanceId}/onenote-sections`
  );
}

export async function fetchAutomationEventCatalog(): Promise<Record<string, string[]>> {
  return apiFetch<Record<string, string[]>>("/api/automations/event-catalog");
}

export async function fetchAutomations(tenantId: number): Promise<Automation[]> {
  return apiFetch<Automation[]>(`/api/automations?tenant_id=${tenantId}`);
}

export async function createAutomation(payload: {
  tenant_id: number;
  connector_instance_id: number;
  name: string;
  event_type: string;
  event_filter?: Record<string, unknown>;
  agent_mode: AgentMode;
  enabled?: boolean;
}): Promise<Automation> {
  return apiFetch<Automation>("/api/automations", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateAutomation(
  automationId: number,
  payload: {
    name?: string;
    event_type?: string;
    event_filter?: Record<string, unknown>;
    agent_mode?: AgentMode;
    enabled?: boolean;
  }
): Promise<Automation> {
  return apiFetch<Automation>(`/api/automations/${automationId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteAutomation(automationId: number): Promise<void> {
  return apiFetchNoContent(`/api/automations/${automationId}`, {
    method: "DELETE",
  });
}

export async function fetchAutomationRuns(automationId: number): Promise<AutomationRun[]> {
  return apiFetch<AutomationRun[]>(`/api/automations/${automationId}/runs`);
}

export async function fetchBriefings(tenantId: number): Promise<Briefing[]> {
  return apiFetch<Briefing[]>(`/api/briefings?tenant_id=${tenantId}`);
}

export async function createBriefing(payload: {
  tenant_id: number;
  name: string;
  briefing_type: BriefingType;
  project_ids: number[];
  schedule_time: string;
  timezone: string;
  enabled?: boolean;
}): Promise<Briefing> {
  return apiFetch<Briefing>("/api/briefings", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateBriefing(
  briefingId: number,
  payload: {
    name?: string;
    briefing_type?: BriefingType;
    project_ids?: number[];
    schedule_time?: string;
    timezone?: string;
    enabled?: boolean;
  }
): Promise<Briefing> {
  return apiFetch<Briefing>(`/api/briefings/${briefingId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteBriefing(briefingId: number): Promise<void> {
  return apiFetchNoContent(`/api/briefings/${briefingId}`, {
    method: "DELETE",
  });
}

export async function fetchBriefingRuns(briefingId: number): Promise<BriefingRun[]> {
  return apiFetch<BriefingRun[]>(`/api/briefings/${briefingId}/runs`);
}

export async function triggerBriefingRun(briefingId: number): Promise<BriefingRun> {
  return apiFetch<BriefingRun>(`/api/briefings/${briefingId}/run`, {
    method: "POST",
  });
}

export async function fetchBriefingIdentities(tenantId: number): Promise<ExternalIdentity[]> {
  return apiFetch<ExternalIdentity[]>(`/api/briefings/identities?tenant_id=${tenantId}`);
}

export async function upsertBriefingIdentities(payload: {
  tenant_id: number;
  identities: Array<{ provider: ExternalIdentityProvider; external_actor_id: string }>;
}): Promise<ExternalIdentity[]> {
  return apiFetch<ExternalIdentity[]>("/api/briefings/identities", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function fetchLLMModels(): Promise<ModelOption[]> {
  return apiFetch<ModelOption[]>("/api/llm/models");
}

export async function fetchLlmStatus(): Promise<LlmStatusResponse> {
  return apiFetch<LlmStatusResponse>("/api/llm/status");
}

export async function fetchTenantIndexMetadata(tenantId: number): Promise<IndexMetadata> {
  return apiFetch<IndexMetadata>(`/api/llm/index-metadata/${tenantId}`);
}

export async function fetchLocalHealth(
  tenantId: number,
  projectId?: number | null
): Promise<LocalHealthResponse> {
  const params = new URLSearchParams({ tenant_id: String(tenantId) });
  if (projectId != null) {
    params.set("project_id", String(projectId));
  }
  return apiFetch<LocalHealthResponse>(`/api/local/health?${params.toString()}`);
}

export async function updateProjectPersona(
  tenantId: number,
  projectId: number,
  personaPrompt: string
): Promise<Project> {
  return apiFetch<Project>(`/api/tenants/${tenantId}/projects/${projectId}`, {
    method: "PATCH",
    body: JSON.stringify({ persona_prompt: personaPrompt }),
  });
}

