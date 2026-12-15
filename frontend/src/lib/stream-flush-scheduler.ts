import type { AgentStep, Citation } from "@/types";

export type StreamFlushDelta = {
  tokens?: string;
  citations?: Citation[];
  statusMessage?: string;
  agentSteps?: AgentStep[];
};

type AnimationFrameHandle = ReturnType<typeof requestAnimationFrame>;

function requestFrame(callback: FrameRequestCallback): AnimationFrameHandle {
  if (typeof requestAnimationFrame === "function") {
    return requestAnimationFrame(callback);
  }

  return setTimeout(() => callback(Date.now()), 16) as unknown as AnimationFrameHandle;
}

function cancelFrame(handle: AnimationFrameHandle): void {
  if (typeof cancelAnimationFrame === "function") {
    cancelAnimationFrame(handle);
    return;
  }

  clearTimeout(handle as unknown as ReturnType<typeof setTimeout>);
}

function hasDelta(delta: StreamFlushDelta): boolean {
  return Boolean(
    delta.tokens ||
      delta.citations?.length ||
      delta.statusMessage !== undefined ||
      delta.agentSteps?.length
  );
}

export function createStreamFlushScheduler(onFlush: (delta: StreamFlushDelta) => void) {
  let frameHandle: AnimationFrameHandle | null = null;
  let pending: StreamFlushDelta = {};

  const flush = () => {
    frameHandle = null;
    if (!hasDelta(pending)) {
      return;
    }

    const delta = pending;
    pending = {};
    onFlush(delta);
  };

  return {
    enqueue(partial: StreamFlushDelta): void {
      pending = {
        tokens: `${pending.tokens ?? ""}${partial.tokens ?? ""}` || undefined,
        citations:
          pending.citations || partial.citations
            ? [...(pending.citations ?? []), ...(partial.citations ?? [])]
            : undefined,
        statusMessage:
          partial.statusMessage !== undefined ? partial.statusMessage : pending.statusMessage,
        agentSteps:
          pending.agentSteps || partial.agentSteps
            ? [...(pending.agentSteps ?? []), ...(partial.agentSteps ?? [])]
            : undefined,
      };

      if (frameHandle === null) {
        frameHandle = requestFrame(flush);
      }
    },

    flushSync(): void {
      if (frameHandle !== null) {
        cancelFrame(frameHandle);
        frameHandle = null;
      }
      flush();
    },

    dropPendingTokens(): void {
      pending = { ...pending, tokens: undefined };
    },

    cancel(): void {
      if (frameHandle !== null) {
        cancelFrame(frameHandle);
        frameHandle = null;
      }
      pending = {};
    },
  };
}
