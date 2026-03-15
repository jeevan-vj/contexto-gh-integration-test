export type Tenant = { id: number; name: string };
export type Project = { id: number; tenant_id: number; name: string };

export type ModelOption = {
  id: string;
  provider: string;
  model: string;
  label: string;
  is_default: boolean;
};

export type Citation = {
  source_name: string;
  source_type:
    | "document"
    | "video"
    | "email"
    | "resolved_chat"
    | "source_code"
    | "github_issue"
    | "github_pr"
    | "github_wiki"
    | "github_discussion"
    | "slack_message"
    | "confluence_page"
    | "jira_issue";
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
};

export type DonePayload = {
  confidence?: number;
  node_timings?: Record<string, number>;
};

export type StreamEvent =
  | { type: "token"; payload: { text: string } }
  | { type: "citation"; payload: Citation }
  | { type: "done"; payload: DonePayload }
  | { type: "error"; payload: { message: string } };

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
}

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

export interface SyncLog {
  id: number;
  connector_instance_id: number;
  sync_type: string;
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

