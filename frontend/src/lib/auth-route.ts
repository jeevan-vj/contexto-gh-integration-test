import type { Route } from "next";

export const SESSION_COOKIE = "contexto_session";

export function dashboardLoginRedirect(pathname: string, hasSession: boolean): string | null {
  if (hasSession) {
    return null;
  }
  if (pathname !== "/dashboard" && !pathname.startsWith("/dashboard/")) {
    return null;
  }
  return `/login?next=${encodeURIComponent(pathname)}`;
}

export function safeInternalPath(next: string | null, fallback: Route = "/dashboard"): Route {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.includes("\\") || next.includes("://")) {
    return fallback;
  }
  if (!next.startsWith("/dashboard")) {
    return fallback;
  }
  return next as Route;
}
