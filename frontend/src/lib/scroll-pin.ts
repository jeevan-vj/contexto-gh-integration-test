export function isNearBottom(
  scrollHeight: number,
  scrollTop: number,
  clientHeight: number,
  threshold: number
): boolean {
  return scrollHeight - scrollTop - clientHeight <= threshold;
}

export function computeScrollTopForBottom(scrollHeight: number): number {
  return scrollHeight;
}
