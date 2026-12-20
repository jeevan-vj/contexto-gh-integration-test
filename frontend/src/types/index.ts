export type Tenant = { id: number; name: string };
export type Project = { id: number; tenant_id: number; name: string; persona_prompt?: string | null };

export type ModelOption = {
  id: string;
  provider: string;
  model: string;
  label: string;
  is_default: boolean;
};

export type Citation = {
  id?: string;
  source_name: string;
  source_type:
    | "document"
    | "video"
    | "email"
    | "resolved_chat"
    | "conversation_memory"
    | "source_code"
    | "github_issue"
    | "github_pr"
    | "github_wiki"
    | "github_discussion"
    | "github_commit"
    | "slack_message"
    | "confluence_page"
    | "jira_issue"
    | "ado_work_item"
    | "ado_wiki"
    | "sharepoint_document"
    | "sharepoint_page"
    | "teams_thread"
    | "onenote_page"
    | "resolved_incident"
    | "web_search";
  snippet: string;
  source_url?: string | null;
  page?: number | null;
  start_time?: number | null;
  end_time?: number | null;
  file_path?: string | null;
  start_line?: number | null;
  end_line?: number | null;
  language?: string | null;
  repo?: string | null;
  issue_number?: number | null;
  pr_number?: number | null;
  state?: string | null;
  author?: string | null;
  tenant_id?: number | null;
  tenant_name?: string | null;
  project_id?: number | null;
  project_name?: string | null;
};

export type DonePayload = {
  answer?: string;
  /** True when the saved answer differs from the streamed text (verify edits, retry pass, mode override). */
  answer_revised?: boolean;
  confidence?: number;
  node_timings?: Record<string, number>;
  retrieve_pass?: number;
  tool_call_count?: number;
  web_search_used?: boolean;
  web_search_result_count?: number;
  web_search_degraded?: boolean;
  context_graph_used?: boolean;
  context_graph_result_count?: number;
  context_graph_latency_ms?: number;
  context_graph_degraded?: boolean;
  context_graph_root_causes?: string[];
  context_graph_actions?: string[];
  context_graph_verification?: string | null;
  agent_mode?: AgentMode;
  mode_summary?: Record<string, unknown> | null;
  verification?: Verification;
  agent_steps?: AgentStep[];
  user_message_id?: number | null;
  assistant_message_id?: number | null;
  user_created_at?: string | null;
  assistant_created_at?: string | null;
  run_id?: string | null;
  session?: {
    id: number;
    title: string;
    updated_at: string;
    is_resolved: boolean;
    scope_mode?: "scoped" | "all_authorized";
  } | null;
};

export type StatusPayload = { stage: string; message?: string };
export type AgentMode =
  | "pipeline"
  | "research"
  | "triage"
  | "root_cause"
  | "fix_plan"
  | "knowledge_gap"
  | "policy_compliance"
  | "incident_commander"
  | "onboarding_tutor";

export type AgentStep = {
  step: string;
  detail: string;
  data?: Record<string, unknown> | null;
  mode?: AgentMode | string | null;
  step_kind?: string | null;
};
export type Verification = {
  enabled: boolean;
  faithfulness: number;
  supported_claims?: string[];
  unsupported_claims?: string[];
  verdict: "grounded" | "partially_grounded" | "ungrounded" | "needs_retry" | "not_enabled";
};

export type ErrorPayload = { code: string; message: string; retryable?: boolean };
export type AnswerResetPayload = { reason: "verify_retry"; pass: number };
export type RunStartedPayload = {
  run_id: string;
  user_message_id: number | null;
  assistant_message_id: number | null;
  user_created_at: string | null;
};

/** Persisted lifecycle of an assistant row. Only `completed` answers feed later prompts and incident drafts. */
export type MessageStatus = "streaming" | "completed" | "interrupted" | "failed";

export type RunInterruptedPayload = {
  reason: "user_cancelled" | "disconnect_timeout" | "server_restart" | "server_error" | "client_disconnected";
};
/** Sent on reattach when the run log has expired: the persisted row, followed by its terminal frame. */
export type SnapshotPayload = { content: string; status: MessageStatus; citations: Citation[] };

export type StreamEvent =
  | { type: "run_started"; payload: RunStartedPayload }
  | { type: "run_interrupted"; payload: RunInterruptedPayload }
  | { type: "snapshot"; payload: SnapshotPayload }
  | { type: "token"; payload: { text: string } }
  | { type: "citation"; payload: Citation }
  | { type: "done"; payload: DonePayload }
  | { type: "status"; payload: StatusPayload }
  | { type: "agent_step"; payload: AgentStep }
  | { type: "error"; payload: ErrorPayload }
  | { type: "answer_reset"; payload: AnswerResetPayload };

export type IngestionJob = {
  id: number;
  tenant_id: number;
  project_id: number;
  source_type: "document" | "video" | "email" | "source_code";
  source_name: string;
  source_url?: string | null;
  storage_provider?: string | null;
  status: string;
  created_at: string;
};

export type ChatAttachment = {
  id: string;
  url: string;
  filename: string;
  content_type: string;
  size?: number;
};

export interface ChatMessageWithThread {
  id: number;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  parent_message_id: number | null;
  reply_count: number;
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
  /** Client-only: whether the error that ended this turn can be retried. */
  retryable?: boolean;
}

export type ChatMessagesPage = {
  messages: ChatMessageWithThread[];
  has_more: boolean;
  next_before_id: number | null;
};

export interface ThreadState {
  parentMessage: ChatMessageWithThread | null;
  replies: ChatMessageWithThread[];
  isOpen: boolean;
}

// Connector types

export interface ConnectorCatalogItem {
  id: string;
  name: string;
  description: string;
  icon: string;
  category: string;
  auth_type: string;
  supported_sources: string[];
  is_featured: boolean;
  implemented?: boolean;
}

export interface SlackChannel {
  id: string;
  name: string;
  is_private: boolean;
  num_members: number;
}

export interface ConfluenceSpace {
  key: string;
  name: string;
  type: string;
}

export interface JiraProject {
  key: string;
  name: string;
  id: string;
}

export interface TeamsChannel {
  team_id: string;
  team_name: string;
  channel_id: string;
  channel_name: string;
}

export interface OneNoteSection {
  owner: string;
  notebook_id: string;
  notebook_name: string;
  section_id: string;
  section_name: string;
}

export interface ConnectorInstance {
  id: number;
  tenant_id: number;
  project_id: number | null;
  connector_id: string;
  display_name: string;
  status: string;
  config: Record<string, unknown>;
  last_sync_at: string | null;
  created_at: string;
  updated_at: string;
  error_message: string | null;
}

export type SyncLogStatus = "running" | "completed" | "completed_with_errors" | "failed" | "canceled";

export interface SyncLog {
  id: number;
  connector_instance_id: number;
  sync_type: string;
  // Older rows or future backend values may not match the union; parse with parseSyncLogStatus.
  status: string;
  items_synced: number;
  status_message: string | null;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
}

export interface SyncStatus {
  is_syncing: boolean;
  sync_log_id: number | null;
  status_message: string | null;
  items_synced: number;
  started_at: string | null;
  elapsed_seconds: number | null;
}

export interface GitHubRepo {
  full_name: string;
  name: string;
  description: string;
  private: boolean;
  html_url: string;
  language: string | null;
  updated_at: string;
}

export interface Automation {
  id: number;
  tenant_id: number;
  project_id: number | null;
  connector_instance_id: number;
  name: string;
  event_type: string;
  event_filter: Record<string, unknown>;
  agent_mode: AgentMode;
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface AutomationRun {
  id: number;
  automation_id: number;
  tenant_id: number;
  status: string;
  trigger_summary: string;
  input_text: string;
  output: Record<string, unknown>;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
}

export type BriefingType = "morning_focus" | "end_of_day";
export type ExternalIdentityProvider = "jira" | "github" | "slack";

export interface ExternalIdentity {
  id: number;
  user_id: number;
  tenant_id: number;
  provider: ExternalIdentityProvider | string;
  external_actor_id: string;
  created_at: string;
  updated_at: string;
}

export interface Briefing {
  id: number;
  owner_user_id: number;
  tenant_id: number;
  name: string;
  briefing_type: BriefingType | string;
  project_ids: number[];
  schedule_time: string;
  timezone: string;
  enabled: boolean;
  next_run_at: string | null;
  last_evidence_cursor_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface BriefingRun {
  id: number;
  briefing_id: number;
  tenant_id: number;
  owner_user_id: number;
  status: string;
  window_start: string;
  window_end: string;
  input_text: string;
  output: Record<string, unknown>;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
}

