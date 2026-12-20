import type { ChatMessage } from "@/stores/chat-stream-store";
import type { MessageStatus } from "@/types";

export type RunIdentity = {
  runId: string;
  userMessageId: number | null;
  assistantMessageId: number | null;
};

/** Appends a finished turn, skipping rows already in history by id (content check only for id-less rows). */
export function appendTurnMessages(prev: ChatMessage[], appended: ChatMessage[]): ChatMessage[] {
  const answer = appended.find((message) => message.role === "assistant");
  const last = prev[prev.length - 1];
  if (answer && answer.id == null && last?.role === "assistant" && last.content === answer.content) {
    return prev;
  }
  const existingIds = new Set(prev.map((message) => message.id).filter((id) => id != null));
  const fresh = appended.filter((message) => message.id == null || !existingIds.has(message.id));
  return fresh.length > 0 ? [...prev, ...fresh] : prev;
}

/** Rows to keep in the transcript when a turn ends by Stop or error, matching what the server persisted. */
export function unfinishedTurnMessages({
  userMessage,
  partialAnswer,
  status,
  run,
  skipUser,
  retryable,
}: {
  userMessage: ChatMessage;
  partialAnswer: string;
  status: Extract<MessageStatus, "interrupted" | "failed">;
  run: RunIdentity | null;
  skipUser: boolean;
  retryable?: boolean;
}): ChatMessage[] {
  const messages: ChatMessage[] = skipUser
    ? []
    : [run?.userMessageId != null ? { ...userMessage, id: run.userMessageId } : userMessage];
  const keepAssistant = partialAnswer.trim() !== "" || (status === "failed" && run?.assistantMessageId != null);
  if (keepAssistant) {
    messages.push({
      id: run?.assistantMessageId ?? undefined,
      role: "assistant",
      content: partialAnswer,
      status,
      run_id: run?.runId,
      retryable,
    });
  }
  return messages;
}
