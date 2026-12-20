import { describe, expect, it } from "vitest";

import { appendTurnMessages, unfinishedTurnMessages } from "@/lib/chat-turn";
import type { ChatMessage } from "@/stores/chat-stream-store";

const question: ChatMessage = { role: "user", content: "Why did payments fail?" };

describe("appendTurnMessages", () => {
  it("dedups by id", () => {
    const prev: ChatMessage[] = [
      { id: 1, role: "user", content: "Why did payments fail?" },
      { id: 2, role: "assistant", content: "The replay window." },
    ];
    const next = appendTurnMessages(prev, [
      { id: 1, role: "user", content: "Why did payments fail?" },
      { id: 2, role: "assistant", content: "The replay window.  " },
    ]);
    expect(next).toBe(prev);
  });

  it("keeps two identical answers with different ids", () => {
    const prev: ChatMessage[] = [
      { id: 1, role: "user", content: "Status?" },
      { id: 2, role: "assistant", content: "Healthy." },
    ];
    const next = appendTurnMessages(prev, [
      { id: 3, role: "user", content: "Status?" },
      { id: 4, role: "assistant", content: "Healthy." },
    ]);
    expect(next.map((message) => message.id)).toEqual([1, 2, 3, 4]);
  });

  it("restores the question a regenerate removed from history", () => {
    const prev: ChatMessage[] = [{ id: 1, role: "user", content: "Earlier?" }, { id: 2, role: "assistant", content: "Yes." }];
    const next = appendTurnMessages(prev, [
      { id: 5, role: "user", content: "Why did payments fail?" },
      { id: 9, role: "assistant", content: "The replay window." },
    ]);
    expect(next.map((message) => message.id)).toEqual([1, 2, 5, 9]);
  });

  it("does not repeat a question already on screen", () => {
    const prev: ChatMessage[] = [{ id: 5, role: "user", content: "Why did payments fail?" }];
    const next = appendTurnMessages(prev, [
      { id: 5, role: "user", content: "Why did payments fail?" },
      { id: 9, role: "assistant", content: "The replay window." },
    ]);
    expect(next.map((message) => message.id)).toEqual([5, 9]);
  });

  it("falls back to the content check for messages without ids", () => {
    const prev: ChatMessage[] = [{ role: "assistant", content: "Healthy." }];
    expect(appendTurnMessages(prev, [question, { role: "assistant", content: "Healthy." }])).toBe(prev);
  });
});

describe("unfinishedTurnMessages", () => {
  it("keeps partial answer as interrupted on stop", () => {
    const messages = unfinishedTurnMessages({
      userMessage: question,
      partialAnswer: "The replay window was",
      status: "interrupted",
      run: { runId: "r1", userMessageId: 10, assistantMessageId: 11 },
      skipUser: false,
    });
    expect(messages).toEqual([
      { ...question, id: 10 },
      { id: 11, role: "assistant", content: "The replay window was", status: "interrupted", run_id: "r1", retryable: undefined },
    ]);
  });

  it("keeps an empty failed answer so the user can retry it", () => {
    const messages = unfinishedTurnMessages({
      userMessage: question,
      partialAnswer: "",
      status: "failed",
      run: { runId: "r2", userMessageId: 20, assistantMessageId: 21 },
      skipUser: true,
      retryable: true,
    });
    expect(messages).toEqual([
      { id: 21, role: "assistant", content: "", status: "failed", run_id: "r2", retryable: true },
    ]);
  });

  it("keeps only the question when a stop arrives before any answer text", () => {
    const messages = unfinishedTurnMessages({
      userMessage: question,
      partialAnswer: "  ",
      status: "interrupted",
      run: null,
      skipUser: false,
    });
    expect(messages).toEqual([question]);
  });
});
