"use client";

export type BootstrapCacheOptions = {
  staleTime?: number;
};

type CacheEntry<T> = {
  value?: T;
  promise?: Promise<T>;
  updatedAt: number;
};

const cache = new Map<string, CacheEntry<unknown>>();

export const DEFAULT_BOOTSTRAP_STALE_TIME = 60_000;

export function getBootstrapCached<T>(
  key: string,
  loader: () => Promise<T>,
  { staleTime = DEFAULT_BOOTSTRAP_STALE_TIME }: BootstrapCacheOptions = {}
): Promise<T> {
  const entry = cache.get(key) as CacheEntry<T> | undefined;
  const now = Date.now();

  if (entry?.value !== undefined && now - entry.updatedAt < staleTime) {
    return Promise.resolve(entry.value);
  }
  if (entry?.promise) {
    return entry.promise;
  }

  const pending = loader()
    .then((value) => {
      cache.set(key, { value, updatedAt: Date.now() });
      return value;
    })
    .catch((error: unknown) => {
      cache.delete(key);
      throw error;
    });

  cache.set(key, { value: entry?.value, promise: pending, updatedAt: entry?.updatedAt ?? 0 });
  return pending;
}

export function invalidateBootstrapCache(key: string): void {
  cache.delete(key);
}

export function clearBootstrapCache(): void {
  cache.clear();
}

export function isDocumentVisible(): boolean {
  return typeof document === "undefined" || document.visibilityState === "visible";
}

export function shouldPauseBackgroundWork(): boolean {
  return !isDocumentVisible();
}
