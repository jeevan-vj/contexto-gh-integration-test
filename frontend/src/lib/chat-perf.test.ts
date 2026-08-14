import { afterEach, describe, expect, it, vi } from "vitest";

import {
  CHAT_PERF_MARKS,
  getChatPerfSnapshot,
  markChatPerf,
  measureChatPerf,
  resetChatPerf,
} from "@/lib/chat-perf";

describe("chat performance helpers", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("records marks and measures when the Performance API is available", () => {
    const mark = vi.fn();
    const measure = vi.fn(() => ({ duration: 12.5 }));
    vi.stubGlobal("performance", {
      mark,
      measure,
      getEntriesByName: vi.fn(() => []),
      clearMarks: vi.fn(),
      clearMeasures: vi.fn(),
    });

    markChatPerf(CHAT_PERF_MARKS.send);
    expect(measureChatPerf("send_to_first_token", CHAT_PERF_MARKS.send, CHAT_PERF_MARKS.firstToken)).toBe(
      12.5
    );
    expect(mark).toHaveBeenCalledWith(CHAT_PERF_MARKS.send);
    expect(measure).toHaveBeenCalledWith(
      "send_to_first_token",
      CHAT_PERF_MARKS.send,
      CHAT_PERF_MARKS.firstToken
    );
  });

  it("is safe without the Performance API", () => {
    vi.stubGlobal("performance", undefined);

    expect(() => markChatPerf(CHAT_PERF_MARKS.send)).not.toThrow();
    expect(measureChatPerf("send_to_done", CHAT_PERF_MARKS.send, CHAT_PERF_MARKS.done)).toBeNull();
    expect(getChatPerfSnapshot()).toEqual({
      sendToFirstByte: null,
      sendToFirstToken: null,
      firstTokenToFirstPaint: null,
      sendToDone: null,
      sendToCancel: null,
    });
    expect(() => resetChatPerf()).not.toThrow();
  });
});
