import type {
  AgentStep,
  AnswerResetPayload,
  Citation,
  DonePayload,
  ErrorPayload,
  RunInterruptedPayload,
  RunStartedPayload,
  SnapshotPayload,
  StreamEvent,
} from "@/types";

export type StatusPayload = { stage: string; message?: string };

export type ParsedStreamCallbacks = {
  onRunStarted?: (payload: RunStartedPayload) => void;
  onToken?: (text: string) => void;
  onCitation?: (citation: Citation) => void;
  onDone?: (payload: DonePayload) => void;
  onStatus?: (payload: StatusPayload) => void;
  onAgentStep?: (payload: AgentStep) => void;
  onError?: (payload: ErrorPayload) => void;
  onAnswerReset?: (payload: AnswerResetPayload) => void;
  onRunInterrupted?: (payload: RunInterruptedPayload) => void;
  onSnapshot?: (payload: SnapshotPayload) => void;
  onParseWarning?: (line: string, err: unknown) => void;
};

/** Highest run sequence id applied so far. Frames at or below it are replays and are dropped. */
export type SeqCursor = { last: number };

export type RunStreamAttempt = { attempt: number; after: number };

export const REATTACH_DELAYS_MS = [1000, 2000, 4000];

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
    case "run_started":
      callbacks.onRunStarted?.(event.payload);
      break;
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
      callbacks.onError?.(event.payload);
      break;
    case "answer_reset":
      callbacks.onAnswerReset?.(event.payload);
      break;
    case "run_interrupted":
      callbacks.onRunInterrupted?.(event.payload);
      break;
    case "snapshot":
      callbacks.onSnapshot?.(event.payload);
      break;
    default:
      assertNever(event);
  }
}

export function processSseBuffer(
  buffer: string,
  callbacks: ParsedStreamCallbacks,
  cursor?: SeqCursor
): string {
  const parts = buffer.split("\n\n");
  const remainder = parts.pop() ?? "";

  for (const chunk of parts) {
    const lines = chunk.split("\n");
    const line = lines.find((x) => x.startsWith("data: "));
    if (!line) continue;
    const idLine = lines.find((x) => x.startsWith("id: "));
    if (idLine && cursor) {
      const seq = Number(idLine.slice(4));
      if (seq <= cursor.last) continue;
      cursor.last = seq;
    }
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
  signal?: AbortSignal,
  cursor?: SeqCursor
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
      buffer = processSseBuffer(buffer, callbacks, cursor);
    }
    if (buffer.trim()) {
      processSseBuffer(buffer + "\n\n", callbacks, cursor);
    }
  } finally {
    reader.releaseLock();
  }
}

function defaultSleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Reads a chat run to its terminal frame. On a network failure (a `TypeError`, or the body ending before
 * `done`, `error` or `run_interrupted`), reopens with the last applied sequence id after 1, 2, then 4
 * seconds. HTTP error responses and aborts are not retried.
 */
export async function streamChatRun({
  open,
  callbacks,
  signal,
  sleep = defaultSleep,
  delaysMs = REATTACH_DELAYS_MS,
}: {
  open: (attempt: RunStreamAttempt) => Promise<Response>;
  callbacks: ParsedStreamCallbacks;
  signal?: AbortSignal;
  sleep?: (ms: number) => Promise<void>;
  delaysMs?: number[];
}): Promise<void> {
  const cursor: SeqCursor = { last: 0 };
  let ended = false;
  const tracked: ParsedStreamCallbacks = {
    ...callbacks,
    onDone: (payload) => {
      ended = true;
      callbacks.onDone?.(payload);
    },
    onError: (payload) => {
      ended = true;
      callbacks.onError?.(payload);
    },
    onRunInterrupted: (payload) => {
      ended = true;
      callbacks.onRunInterrupted?.(payload);
    },
  };

  for (let attempt = 0; ; attempt++) {
    try {
      const response = await open({ attempt, after: cursor.last });
      await readChatSseStream(response, tracked, signal, cursor);
      if (ended) return;
      throw new TypeError("Stream ended before the answer completed");
    } catch (err) {
      if (!(err instanceof TypeError) || attempt >= delaysMs.length || signal?.aborted) throw err;
      await sleep(delaysMs[attempt]);
    }
  }
}
