import type { BriefingRun, Citation } from "@/types";

export function extractBriefingFinalAnswer(run: BriefingRun): {
  answer: string;
  citations: Citation[];
  confidence: number | null;
} {
  const output = run.output ?? {};
  const finalAnswer = (output.final_answer as Record<string, unknown> | undefined) ?? {};
  const answer =
    typeof finalAnswer.answer === "string"
      ? finalAnswer.answer
      : run.error_message || "No output captured";
  const citations = Array.isArray(finalAnswer.citations)
    ? (finalAnswer.citations as Citation[])
    : [];
  const confidence =
    typeof finalAnswer.confidence === "number" ? finalAnswer.confidence : null;
  return { answer, citations, confidence };
}

export function formatBriefingSchedule(scheduleTime: string, timezone: string): string {
  return `${scheduleTime} (${timezone})`;
}

export function listCommonTimezones(): string[] {
  const fallback = [
    "UTC",
    "Pacific/Auckland",
    "Australia/Sydney",
    "Asia/Singapore",
    "Europe/London",
    "America/New_York",
    "America/Los_Angeles",
  ];
  try {
    const supported = (
      Intl as unknown as { supportedValuesOf?: (key: string) => string[] }
    ).supportedValuesOf?.("timeZone");
    if (supported && supported.length > 0) return supported;
  } catch {
    // ignore
  }
  return fallback;
}
