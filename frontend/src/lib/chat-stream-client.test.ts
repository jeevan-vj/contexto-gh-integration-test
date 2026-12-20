import { describe, expect, it, vi } from "vitest";

import {
  dispatchStreamEvent,
  parseStreamEventLine,
  processSseBuffer,
  streamChatRun,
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

  it("dispatches run_started events", () => {
    const onRunStarted = vi.fn();
    processSseBuffer(
      'data: {"type":"run_started","payload":{"run_id":"r1","user_message_id":10,"assistant_message_id":11,"user_created_at":null}}\n\n',
      { onRunStarted }
    );
    expect(onRunStarted).toHaveBeenCalledWith({
      run_id: "r1",
      user_message_id: 10,
      assistant_message_id: 11,
      user_created_at: null,
    });
  });

  it("passes the retryable flag on error events", () => {
    const onError = vi.fn();
    processSseBuffer('data: {"type":"error","payload":{"code":"LLM_AUTH","message":"bad key","retryable":false}}\n\n', {
      onError,
    });
    expect(onError).toHaveBeenCalledWith({ code: "LLM_AUTH", message: "bad key", retryable: false });
  });

  it("drops duplicate seq", () => {
    const tokens: string[] = [];
    const cursor = { last: 0 };
    const frames =
      'id: 1\ndata: {"type":"token","payload":{"text":"a"}}\n\n' +
      'id: 2\ndata: {"type":"token","payload":{"text":"b"}}\n\n' +
      'id: 2\ndata: {"type":"token","payload":{"text":"b"}}\n\n' +
      'id: 1\ndata: {"type":"token","payload":{"text":"a"}}\n\n' +
      'id: 3\ndata: {"type":"token","payload":{"text":"c"}}\n\n';
    processSseBuffer(frames, { onToken: (token) => tokens.push(token) }, cursor);
    expect(tokens).toEqual(["a", "b", "c"]);
    expect(cursor.last).toBe(3);
  });

  it("dispatches run_interrupted and snapshot events", () => {
    const onRunInterrupted = vi.fn();
    const onSnapshot = vi.fn();
    processSseBuffer(
      'data: {"type":"snapshot","payload":{"content":"Half","status":"interrupted","citations":[]}}\n\n' +
        'data: {"type":"run_interrupted","payload":{"reason":"user_cancelled"}}\n\n',
      { onRunInterrupted, onSnapshot }
    );
    expect(onSnapshot).toHaveBeenCalledWith({ content: "Half", status: "interrupted", citations: [] });
    expect(onRunInterrupted).toHaveBeenCalledWith({ reason: "user_cancelled" });
  });

  it("reattaches with backoff on network error", async () => {
    const encoder = new TextEncoder();
    let pulls = 0;
    const dropping = new Response(
      new ReadableStream({
        pull(controller) {
          if (pulls++ > 0) {
            controller.error(new TypeError("network error"));
            return;
          }
          controller.enqueue(
            encoder.encode(
              'id: 1\ndata: {"type":"run_started","payload":{"run_id":"r1","user_message_id":1,"assistant_message_id":2,"user_created_at":null}}\n\n' +
                'id: 2\ndata: {"type":"token","payload":{"text":"Restart "}}\n\n'
            )
          );
        },
      })
    );
    const resumed = new Response(
      'id: 2\ndata: {"type":"token","payload":{"text":"Restart "}}\n\n' +
        'id: 3\ndata: {"type":"token","payload":{"text":"the worker."}}\n\n' +
        'id: 4\ndata: {"type":"done","payload":{"answer":"Restart the worker."}}\n\n'
    );
    const open = vi.fn().mockResolvedValueOnce(dropping).mockResolvedValueOnce(resumed);
    const sleep = vi.fn().mockResolvedValue(undefined);
    const tokens: string[] = [];
    const onDone = vi.fn();

    await streamChatRun({
      open,
      callbacks: { onToken: (token) => tokens.push(token), onDone },
      sleep,
    });

    expect(open.mock.calls.map((call) => call[0])).toEqual([{ attempt: 0, after: 0 }, { attempt: 1, after: 2 }]);
    expect(sleep).toHaveBeenCalledWith(1000);
    expect(tokens.join("")).toBe("Restart the worker.");
    expect(onDone).toHaveBeenCalledOnce();
  });

  it("gives up after three reattach attempts", async () => {
    const open = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    const sleep = vi.fn().mockResolvedValue(undefined);

    await expect(streamChatRun({ open, callbacks: {}, sleep })).rejects.toThrow("Failed to fetch");

    expect(open).toHaveBeenCalledTimes(4);
    expect(sleep.mock.calls.map((call) => call[0])).toEqual([1000, 2000, 4000]);
  });

  it("does not retry an HTTP error response", async () => {
    const open = vi.fn().mockResolvedValue(new Response('{"detail":"Run not found"}', { status: 404 }));
    const sleep = vi.fn();

    await expect(streamChatRun({ open, callbacks: {}, sleep })).rejects.toThrow("Run not found");

    expect(open).toHaveBeenCalledTimes(1);
  });

  it("ignores SSE comment frames such as heartbeats", () => {
    const tokens: string[] = [];
    const onParseWarning = vi.fn();
    const remainder = processSseBuffer(
      ': ping\n\ndata: {"type":"token","payload":{"text":"a"}}\n\n: ping\n\n',
      { onToken: (token) => tokens.push(token), onParseWarning }
    );
    expect(tokens).toEqual(["a"]);
    expect(onParseWarning).not.toHaveBeenCalled();
    expect(remainder).toBe("");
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
