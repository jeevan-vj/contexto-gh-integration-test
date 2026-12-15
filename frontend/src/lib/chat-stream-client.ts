import type { AgentStep, AnswerResetPayload, Citation, DonePayload, StreamEvent } from "@/types";

export type StatusPayload = { stage: string; message?: string };
export type ErrorPayload = { code: string; message: string };

export type ParsedStreamCallbacks = {
  onToken?: (text: string) => void;
  onCitation?: (citation: Citation) => void;
  onDone?: (payload: DonePayload) => void;
  onStatus?: (payload: StatusPayload) => void;
  onAgentStep?: (payload: AgentStep) => void;
  onError?: (payload: ErrorPayload) => void;
  onAnswerReset?: (payload: AnswerResetPayload) => void;
  onParseWarning?: (line: string, err: unknown) => void;
};

function assertNever(value: never): never {
  throw new Error(`Unhandled stream event: ${JSON.stringify(value)}`);
}

export function parseStreamEventLine(line: string): StreamEvent | null {
  if (!line.startsWith("data: ")) {
    return null;
  }
  const payload = line.slice(6).trim();
  if (!payload) {
    return null;
  }
  return JSON.parse(payload) as StreamEvent;
}

export function dispatchStreamEvent(event: StreamEvent, callbacks: ParsedStreamCallbacks): void {
  switch (event.type) {
    case "token":
      callbacks.onToken?.(event.payload.text);
      break;
    case "citation":
      callbacks.onCitation?.(event.payload);
      break;
    case "done":
      callbacks.onDone?.(event.payload as DonePayload);
      break;
    case "status":
      callbacks.onStatus?.(event.payload as StatusPayload);
      break;
    case "agent_step":
      callbacks.onAgentStep?.(event.payload as AgentStep);
      break;
    case "error":
      callbacks.onError?.(event.payload as ErrorPayload);
      break;
    case "answer_reset":
      callbacks.onAnswerReset?.(event.payload);
      break;
    default:
      assertNever(event);
  }
}

export function processSseBuffer(
  buffer: string,
  callbacks: ParsedStreamCallbacks
): string {
  const parts = buffer.split("\n\n");
  const remainder = parts.pop() ?? "";

  for (const chunk of parts) {
    const line = chunk.split("\n").find((x) => x.startsWith("data: "));
    if (!line) continue;
    try {
      const event = parseStreamEventLine(line);
      if (event) {
        dispatchStreamEvent(event, callbacks);
      }
    } catch (err) {
      callbacks.onParseWarning?.(line, err);
    }
  }

  return remainder;
}

export async function readChatSseStream(
  response: Response,
  callbacks: ParsedStreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  if (!response.ok || !response.body) {
    let detail = `Request failed (${response.status})`;
    try {
      const text = await response.text();
      if (text) {
        try {
          const json = JSON.parse(text) as { detail?: string };
          detail = json.detail ?? text;
        } catch {
          detail = text.slice(0, 200);
        }
      }
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      if (signal?.aborted) {
        await reader.cancel();
        throw new DOMException("Aborted", "AbortError");
      }

      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      buffer = processSseBuffer(buffer, callbacks);
    }
    if (buffer.trim()) {
      processSseBuffer(buffer + "\n\n", callbacks);
    }
  } finally {
    reader.releaseLock();
  }
}
