export type Tenant = { id: number; name: string };
export type Project = { id: number; tenant_id: number; name: string };

export type Citation = {
  source_name: string;
  source_type: "document" | "video" | "email" | "resolved_chat" | "source_code";
  snippet: string;
  source_url?: string | null;
  page?: number | null;
  start_time?: number | null;
  end_time?: number | null;
  file_path?: string | null;
  start_line?: number | null;
  end_line?: number | null;
  language?: string | null;
};

export type StreamEvent =
  | { type: "token"; payload: { text: string } }
  | { type: "citation"; payload: Citation }
  | { type: "done"; payload: Record<string, never> }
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

