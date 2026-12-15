import { describe, expect, it, vi } from "vitest";

import {
  dispatchStreamEvent,
  parseStreamEventLine,
  processSseBuffer,
} from "@/lib/chat-stream-client";

describe("chat-stream-client", () => {
  it("parses token events", () => {
    const event = parseStreamEventLine('data: {"type":"token","payload":{"text":"hi"}}');
    expect(event?.type).toBe("token");
    if (event?.type === "token") {
      expect(event.payload.text).toBe("hi");
    }
  });

  it("dispatches status and error callbacks", () => {
    const onStatus = vi.fn();
    const onError = vi.fn();
    dispatchStreamEvent(
      { type: "status", payload: { stage: "retrieve", message: "Searching..." } },
      { onStatus, onError }
    );
    dispatchStreamEvent(
      { type: "error", payload: { code: "STREAM_FAILED", message: "failed" } },
      { onStatus, onError }
    );
    expect(onStatus).toHaveBeenCalledWith({ stage: "retrieve", message: "Searching..." });
    expect(onError).toHaveBeenCalledWith({ code: "STREAM_FAILED", message: "failed" });
  });

  it("dispatches agent_step events", () => {
    const onAgentStep = vi.fn();
    dispatchStreamEvent(
      {
        type: "agent_step",
        payload: {
          step: "verify",
          detail: "Removed unsupported claim",
          data: { faithfulness: 0.82 },
          mode: "fix_plan",
          step_kind: "verification",
        },
      },
      { onAgentStep }
    );
    expect(onAgentStep).toHaveBeenCalledWith({
      step: "verify",
      detail: "Removed unsupported claim",
      data: { faithfulness: 0.82 },
      mode: "fix_plan",
      step_kind: "verification",
    });
  });

  it("dispatches answer_reset events", () => {
    const onAnswerReset = vi.fn();
    processSseBuffer(
      'data: {"type":"answer_reset","payload":{"reason":"verify_retry","pass":1}}\n\n',
      { onAnswerReset }
    );
    expect(onAnswerReset).toHaveBeenCalledWith({ reason: "verify_retry", pass: 1 });
  });

  it("keeps the chunk id on citation events", () => {
    const onCitation = vi.fn();
    processSseBuffer(
      'data: {"type":"citation","payload":{"id":"11111111-1111-5111-8111-111111111111","source_name":"jira/APX-101","source_type":"jira_issue","snippet":"pool"}}\n\n',
      { onCitation }
    );
    expect(onCitation).toHaveBeenCalledOnce();
    expect(onCitation.mock.calls[0][0].id).toBe("11111111-1111-5111-8111-111111111111");
  });

  it("processes buffered SSE chunks", () => {
    const tokens: string[] = [];
    const remainder = processSseBuffer(
      'data: {"type":"token","payload":{"text":"a"}}\n\ndata: {"type":"token","payload":{"text":"b"}}\n\npartial',
      { onToken: (token) => tokens.push(token) }
    );
    expect(tokens).toEqual(["a", "b"]);
    expect(remainder).toBe("partial");
  });

  it("parses mixed SSE chunks including agent_step and done", () => {
    const seen: string[] = [];
    const done = vi.fn();
    const remainder = processSseBuffer(
      [
        'data: {"type":"agent_step","payload":{"step":"retrieve","detail":"expanded","data":null}}',
        "",
        'data: {"type":"done","payload":{"confidence":0.9,"agent_mode":"fix_plan","mode_summary":{"fix_steps":["a"]}}}',
      ].join("\n") + "\n\n",
      {
        onAgentStep: (payload) => seen.push(`${payload.step}:${payload.detail}`),
        onDone: done,
      }
    );
    expect(remainder).toBe("");
    expect(seen).toEqual(["retrieve:expanded"]);
    expect(done).toHaveBeenCalledOnce();
    expect(done.mock.calls[0][0].agent_mode).toBe("fix_plan");
    expect(done.mock.calls[0][0].mode_summary.fix_steps[0]).toBe("a");
  });
});
