const TOKEN_KEY = "contexto_access_token";
const SCOPE_KEYS = ["contexto.tenantId", "contexto.projectId", "contexto.scopeMode"] as const;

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
}

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) ?? "";
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY);
}

export function signOut() {
  clearToken();
  clearPersistedScope();
}
