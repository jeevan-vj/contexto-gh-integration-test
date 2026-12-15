import { afterEach, describe, expect, it, vi } from "vitest";

import { createStreamFlushScheduler } from "@/lib/stream-flush-scheduler";

describe("createStreamFlushScheduler", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("drops pending tokens but keeps pending status and agent steps", () => {
    let frame: FrameRequestCallback | undefined;
    const onFlush = vi.fn();
    vi.stubGlobal("requestAnimationFrame", vi.fn((callback: FrameRequestCallback) => {
      frame = callback;
      return 1;
    }));
    vi.stubGlobal("cancelAnimationFrame", vi.fn());

    const scheduler = createStreamFlushScheduler(onFlush);
    scheduler.enqueue({
      tokens: "first draft",
      statusMessage: "Verifying",
      agentSteps: [{ step: "verify", detail: "retrying" }],
    });
    scheduler.dropPendingTokens();
    scheduler.enqueue({ tokens: "verified" });
    frame?.(0);

    expect(onFlush).toHaveBeenCalledOnce();
    expect(onFlush).toHaveBeenCalledWith({
      tokens: "verified",
      citations: undefined,
      statusMessage: "Verifying",
      agentSteps: [{ step: "verify", detail: "retrying" }],
    });
  });

  it("coalesces deltas queued in the same animation frame", () => {
    let frame: FrameRequestCallback | undefined;
    const onFlush = vi.fn();
    vi.stubGlobal("requestAnimationFrame", vi.fn((callback: FrameRequestCallback) => {
      frame = callback;
      return 1;
    }));
    vi.stubGlobal("cancelAnimationFrame", vi.fn());

    const scheduler = createStreamFlushScheduler(onFlush);
    scheduler.enqueue({ tokens: "hello " });
    scheduler.enqueue({
      tokens: "world",
      citations: [{ source_name: "runbook", source_type: "document", snippet: "excerpt" }],
      statusMessage: "Synthesizing",
      agentSteps: [{ step: "retrieve", detail: "Found evidence" }],
    });

    expect(onFlush).not.toHaveBeenCalled();
    frame?.(0);

    expect(onFlush).toHaveBeenCalledTimes(1);
    expect(onFlush).toHaveBeenCalledWith({
      tokens: "hello world",
      citations: [{ source_name: "runbook", source_type: "document", snippet: "excerpt" }],
      statusMessage: "Synthesizing",
      agentSteps: [{ step: "retrieve", detail: "Found evidence" }],
    });
  });

  it("flushes synchronously and cancels the pending animation frame", () => {
    const onFlush = vi.fn();
    const cancelAnimationFrame = vi.fn();
    vi.stubGlobal("requestAnimationFrame", vi.fn(() => 42));
    vi.stubGlobal("cancelAnimationFrame", cancelAnimationFrame);

    const scheduler = createStreamFlushScheduler(onFlush);
    scheduler.enqueue({ tokens: "final token" });
    scheduler.flushSync();

    expect(cancelAnimationFrame).toHaveBeenCalledWith(42);
    expect(onFlush).toHaveBeenCalledTimes(1);
    expect(onFlush).toHaveBeenCalledWith({ tokens: "final token" });
  });
});
