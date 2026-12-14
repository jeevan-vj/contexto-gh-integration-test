const CITATIONS_MARK = "CITATIONS_JSON";

function citationsMarkerIndex(text: string): number {
  const idx = text.indexOf(CITATIONS_MARK);
  if (idx === -1) {
    return -1;
  }
  let start = idx;
  while (start > 0 && text[start - 1] === "_") {
    start -= 1;
  }
  return start;
}

const EVIDENCE_HEADING_RE =
  /(?:^|\n)\s*(?:\*\*|__|`|#+\s*)?(?:Evidence|EVIDENCE)\s*:?(?:\*\*|__|`)?\s*:?\s*(?:\n+\s*)?\[/i;

const EVIDENCE_OBJECT_KEYS = new Set([
  "id",
  "source_name",
  "snippet",
  "source_type",
  "source_url",
]);

function looksLikeEvidenceJson(candidate: string): boolean {
  const stripped = candidate.trim();
  if (!stripped.startsWith("[")) {
    return false;
  }
  if (stripped.includes('"source_name"') && (stripped.includes('"snippet"') || stripped.includes('"id"'))) {
    return true;
  }
  try {
    const data = JSON.parse(stripped) as unknown;
    if (!Array.isArray(data) || data.length === 0) {
      return false;
    }
    const first = data[0];
    if (!first || typeof first !== "object") {
      return false;
    }
    const keys = Object.keys(first as Record<string, unknown>);
    return keys.filter((key) => EVIDENCE_OBJECT_KEYS.has(key)).length >= 2;
  } catch {
    return false;
  }
}

/** Drop model-echoed EVIDENCE JSON / delimiter tails from user-facing answer text. */
export function stripEchoedEvidence(text: string): string {
  if (!text) {
    return text;
  }

  let out = text;
  const delimiterIdx = citationsMarkerIndex(out);
  if (delimiterIdx !== -1) {
    out = out.slice(0, delimiterIdx).trimEnd();
  }

  const match = EVIDENCE_HEADING_RE.exec(out);
  if (match && match.index !== undefined) {
    return out.slice(0, match.index).trimEnd();
  }

  const idx = out.lastIndexOf("\n[");
  if (idx !== -1 && looksLikeEvidenceJson(out.slice(idx + 1))) {
    return out.slice(0, idx).trimEnd();
  }
  if (out.trimStart().startsWith("[") && looksLikeEvidenceJson(out)) {
    return "";
  }

  return out;
}

/** Strip synthesis JSON wrapper / evidence echo when a local model ignores streaming format. */
export function normalizeAssistantAnswer(raw: string): string {
  const trimmed = raw.trim();
  if (trimmed.startsWith("{")) {
    try {
      const parsed = JSON.parse(trimmed) as { answer?: unknown };
      if (typeof parsed.answer === "string" && parsed.answer.trim()) {
        return stripEchoedEvidence(parsed.answer);
      }
    } catch {
      // Not JSON — fall through to evidence stripping.
    }
  }

  return stripEchoedEvidence(raw);
}
