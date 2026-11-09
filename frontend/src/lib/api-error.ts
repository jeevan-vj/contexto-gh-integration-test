const MAX_DETAIL_LENGTH = 300;

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export function safeErrorDetail(status: number, body: string): string {
  const fallback = fallbackDetail(status);
  const trimmed = body.trim();
  if (!trimmed || trimmed.startsWith("<")) {
    return fallback;
  }
  try {
    const parsed = JSON.parse(trimmed) as { detail?: unknown };
    const text = detailText(parsed.detail);
    if (!text) {
      return fallback;
    }
    return clip(text);
  } catch {
    return fallback;
  }
}

function fallbackDetail(status: number): string {
  if (status === 401) {
    return "Sign in required";
  }
  if (status === 403) {
    return "You do not have access to this action";
  }
  return `Request failed: ${status}`;
}

function detailText(detail: unknown): string {
  if (typeof detail === "string") {
    return detail.trim();
  }
  if (!Array.isArray(detail)) {
    return "";
  }
  return detail
    .map((item) => {
      if (typeof item === "string") {
        return item.trim();
      }
      if (item && typeof item === "object" && "msg" in item && typeof item.msg === "string") {
        return item.msg.trim();
      }
      return "";
    })
    .filter(Boolean)
    .join(" ");
}

function clip(value: string): string {
  const normalized = value.replace(/\s+/g, " ").trim();
  if (normalized.length <= MAX_DETAIL_LENGTH) {
    return normalized;
  }
  return normalized.slice(0, MAX_DETAIL_LENGTH);
}
