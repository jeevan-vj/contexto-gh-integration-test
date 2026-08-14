import type { AgentMode } from "@/types";

type ChatRequestAttachment = {
  url: string;
  filename: string;
  content_type: string;
};

type ChatRequestHistoryMessage = {
  role: "user" | "assistant";
  content: string;
};

export type ChatScopeMode = "scoped" | "all_authorized";

export type BuildChatRequestArgs = {
  message: string;
  scopeMode?: ChatScopeMode;
  tenantId?: number | null;
  projectId?: number | null;
  sessionId?: number | null;
  parentMessageId?: number | null;
  chatHistory: ChatRequestHistoryMessage[];
  attachments: ChatRequestAttachment[];
  modelId?: string | null;
  agentMode?: AgentMode | null;
  researchMode?: boolean;
  webSearch?: boolean;
  regenerateAssistantMessageId?: number | null;
  editUserMessageId?: number | null;
};

export function buildChatRequestBody(args: BuildChatRequestArgs) {
  const scopeMode = args.scopeMode ?? "scoped";
  const isGeneric = scopeMode === "all_authorized";

  return {
    message: args.message,
    scope_mode: scopeMode,
    tenant_id: isGeneric ? null : args.tenantId ?? null,
    project_id: isGeneric ? null : args.projectId ?? null,
    session_id: args.sessionId ?? null,
    parent_message_id: args.parentMessageId ?? null,
    chat_history: args.sessionId ? [] : args.chatHistory,
    attachments: isGeneric ? [] : args.attachments,
    model_id: args.modelId ?? null,
    agent_mode: args.agentMode ?? null,
    research_mode: args.researchMode ?? (args.agentMode === "research"),
    web_search: args.webSearch ?? false,
    regenerate_assistant_message_id: args.regenerateAssistantMessageId ?? null,
    edit_user_message_id: args.editUserMessageId ?? null,
  };
}
