"use client";

import { useCallback, useEffect, useRef } from "react";

import { computeScrollTopForBottom, isNearBottom } from "@/lib/scroll-pin";

export { isNearBottom } from "@/lib/scroll-pin";

const DEFAULT_THRESHOLD = 32;

type PinnedScrollOptions = {
  threshold?: number;
};

function requestFrame(callback: FrameRequestCallback): ReturnType<typeof requestAnimationFrame> {
  if (typeof requestAnimationFrame === "function") {
    return requestAnimationFrame(callback);
  }

  return setTimeout(() => callback(Date.now()), 16) as unknown as ReturnType<typeof requestAnimationFrame>;
}

function cancelFrame(handle: ReturnType<typeof requestAnimationFrame>): void {
  if (typeof cancelAnimationFrame === "function") {
    cancelAnimationFrame(handle);
    return;
  }

  clearTimeout(handle as unknown as ReturnType<typeof setTimeout>);
}

export function usePinnedScroll(options: PinnedScrollOptions = {}) {
  const threshold = options.threshold ?? DEFAULT_THRESHOLD;
  const containerRef = useRef<HTMLElement | null>(null);
  const sentinelRef = useRef<HTMLElement | null>(null);
  const isPinnedRef = useRef(true);
  const streamingRef = useRef(false);
  const scrollFrameRef = useRef<ReturnType<typeof requestAnimationFrame> | null>(null);

  const updatePinnedFromMetrics = useCallback(() => {
    const container = containerRef.current;
    if (!container) {
      return;
    }

    isPinnedRef.current = isNearBottom(
      container.scrollHeight,
      container.scrollTop,
      container.clientHeight,
      threshold
    );
  }, [threshold]);

  const onScroll = useCallback(() => {
    updatePinnedFromMetrics();
  }, [updatePinnedFromMetrics]);

  const scheduleScrollToBottom = useCallback(() => {
    if (!isPinnedRef.current || scrollFrameRef.current !== null) {
      return;
    }

    scrollFrameRef.current = requestFrame(() => {
      scrollFrameRef.current = null;
      const container = containerRef.current;
      if (container && isPinnedRef.current) {
        container.scrollTop = computeScrollTopForBottom(container.scrollHeight);
      }
    });
  }, []);

  const setStreaming = useCallback((streaming: boolean) => {
    streamingRef.current = streaming;
    const container = containerRef.current;
    if (container) {
      container.style.scrollBehavior = streaming ? "auto" : "";
    }
  }, []);

  useEffect(() => {
    const container = containerRef.current;
    const sentinel = sentinelRef.current;
    if (!container || !sentinel) {
      return;
    }

    container.style.scrollBehavior = streamingRef.current ? "auto" : "";
    updatePinnedFromMetrics();

    if (typeof IntersectionObserver !== "function") {
      return;
    }

    const observer = new IntersectionObserver(
      ([entry]) => {
        isPinnedRef.current = entry?.isIntersecting ?? false;
      },
      { root: container, threshold: 0.99 }
    );
    observer.observe(sentinel);

    return () => observer.disconnect();
  }, [updatePinnedFromMetrics]);

  useEffect(() => {
    return () => {
      if (scrollFrameRef.current !== null) {
        cancelFrame(scrollFrameRef.current);
      }
    };
  }, []);

  return {
    containerRef,
    sentinelRef,
    isPinnedRef,
    scheduleScrollToBottom,
    onScroll,
    setStreaming,
  };
}
