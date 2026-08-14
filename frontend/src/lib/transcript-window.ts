/** Soft cap for mounted transcript rows (TanStack Virtual blocked by registry policy). */
export const MAX_MOUNTED_TRANSCRIPT_ROWS = 80;
export const TRANSCRIPT_OVERSCAN = 8;
export const ESTIMATED_ROW_HEIGHT = 140;

export function computeTranscriptWindow(
  total: number,
  scrollTop: number,
  viewportHeight: number,
  maxMounted = MAX_MOUNTED_TRANSCRIPT_ROWS,
  overscan = TRANSCRIPT_OVERSCAN,
  estimatedRowHeight = ESTIMATED_ROW_HEIGHT
): { start: number; end: number } {
  if (total <= maxMounted) {
    return { start: 0, end: total };
  }
  const approxIndex = Math.floor(scrollTop / estimatedRowHeight);
  const visibleCount = Math.ceil(viewportHeight / estimatedRowHeight) + overscan * 2;
  const cappedVisible = Math.min(maxMounted, visibleCount);
  const start = Math.max(0, approxIndex - overscan);
  const end = Math.min(total, start + cappedVisible);
  const adjustedStart = Math.max(0, end - cappedVisible);
  return { start: adjustedStart, end };
}
