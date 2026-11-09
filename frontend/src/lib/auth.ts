import { SESSION_COOKIE } from "@/lib/auth-route";

const TOKEN_KEY = "contexto_access_token";
const SCOPE_KEYS = ["contexto.tenantId", "contexto.projectId", "contexto.scopeMode"] as const;

function writeSessionCookie(active: boolean) {
  if (typeof document === "undefined") {
    return;
  }
  document.cookie = active
    ? `${SESSION_COOKIE}=1; Path=/; SameSite=Lax`
    : `${SESSION_COOKIE}=; Path=/; Max-Age=0; SameSite=Lax`;
}

function clearPersistedScope() {
  if (typeof window === "undefined") {
    return;
  }
  for (const key of SCOPE_KEYS) {
    window.sessionStorage.removeItem(key);
  }
}

export function setToken(token: string) {
  localStorage.setItem(TOKEN_KEY, token);
  clearPersistedScope();
  writeSessionCookie(true);
}

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) ?? "";
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY);
  writeSessionCookie(false);
}

export function signOut() {
  clearToken();
  clearPersistedScope();
}
