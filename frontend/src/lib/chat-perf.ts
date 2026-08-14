export const CHAT_PERF_MARKS = {
  send: "chat_send",
  firstByte: "chat_first_byte",
  firstToken: "chat_first_token",
  firstPaint: "chat_first_paint",
  done: "chat_done",
  cancel: "chat_cancel",
} as const;

const CHAT_PERF_MEASURES = {
  sendToFirstByte: ["chat_send_to_first_byte", CHAT_PERF_MARKS.send, CHAT_PERF_MARKS.firstByte],
  sendToFirstToken: ["chat_send_to_first_token", CHAT_PERF_MARKS.send, CHAT_PERF_MARKS.firstToken],
  firstTokenToFirstPaint: [
    "chat_first_token_to_first_paint",
    CHAT_PERF_MARKS.firstToken,
    CHAT_PERF_MARKS.firstPaint,
  ],
  sendToDone: ["chat_send_to_done", CHAT_PERF_MARKS.send, CHAT_PERF_MARKS.done],
  sendToCancel: ["chat_send_to_cancel", CHAT_PERF_MARKS.send, CHAT_PERF_MARKS.cancel],
} as const;

function getPerformance(): Performance | undefined {
  return typeof globalThis.performance === "undefined" ? undefined : globalThis.performance;
}

export function markChatPerf(name: string): void {
  try {
    getPerformance()?.mark(name);
  } catch {
    // Performance marks must never affect the chat request path.
  }
}

export function measureChatPerf(measureName: string, start: string, end: string): number | null {
  const perf = getPerformance();
  if (!perf) {
    return null;
  }

  try {
    const measured = perf.measure(measureName, start, end);
    if (typeof measured?.duration === "number") {
      return measured.duration;
    }

    const latestEntry = perf.getEntriesByName(measureName).at(-1);
    return typeof latestEntry?.duration === "number" ? latestEntry.duration : null;
  } catch {
    return null;
  }
}

export function getChatPerfSnapshot(): Record<string, number | null> {
  return Object.fromEntries(
    Object.entries(CHAT_PERF_MEASURES).map(([key, [measureName, start, end]]) => [
      key,
      measureChatPerf(measureName, start, end),
    ])
  );
}

export function resetChatPerf(): void {
  const perf = getPerformance();
  if (!perf) {
    return;
  }

  try {
    perf.clearMarks();
    perf.clearMeasures();
  } catch {
    // Performance APIs can be partially implemented in embedded webviews.
  }
}

declare global {
  interface Window {
    __CONTEXTO_CHAT_PERF__?: {
      snapshot: () => Record<string, number | null>;
    };
  }
}

if (typeof window !== "undefined") {
  // Defer until after hydration so module evaluation never mutates the document
  // during the first SSR/client render pass.
  queueMicrotask(() => {
    window.__CONTEXTO_CHAT_PERF__ = {
      snapshot: getChatPerfSnapshot,
    };
  });
}
