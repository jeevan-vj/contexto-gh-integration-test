import { describe, expect, it } from "vitest";

import { createChatStreamStore } from "@/stores/chat-stream-store";

describe("createChatStreamStore", () => {
  it("keeps independent state for each store instance", () => {
    const main = createChatStreamStore();
    const thread = createChatStreamStore();

    main.getState().appendAnswer("Main response");
    thread.getState().appendAnswer("Thread response");

    expect(main.getState().answer).toBe("Main response");
    expect(thread.getState().answer).toBe("Thread response");
  });

  it("normalizes persisted assistant messages and applies done metadata", () => {
    const store = createChatStreamStore();
    store.getState().loadHistory([
      {
        id: 1,
        role: "assistant",
        content: '{"answer":"Grounded answer"}',
        created_at: "2026-08-14T00:00:00Z",
        context_graph_used: true,
        context_graph_result_count: 2,
        context_graph_root_causes: ["replay window"],
        context_graph_actions: ["set window to 420"],
      },
    ]);
    store.getState().applyDoneMetadata({
      confidence: 0.92,
      agent_mode: "triage",
      agent_steps: [{ step: "verify", detail: "Evidence supported" }],
      context_graph_used: true,
      context_graph_result_count: 2,
      context_graph_degraded: false,
      context_graph_root_causes: ["replay window"],
      context_graph_actions: ["set window to 420"],
    });

    expect(store.getState().chatHistory[0]?.content).toBe("Grounded answer");
    expect(store.getState().chatHistory[0]).toMatchObject({
      context_graph_used: true,
      context_graph_result_count: 2,
      context_graph_root_causes: ["replay window"],
      context_graph_actions: ["set window to 420"],
    });
    expect(store.getState()).toMatchObject({
      confidence: 0.92,
      agentMode: "triage",
      agentSteps: [{ step: "verify", detail: "Evidence supported" }],
      contextGraphUsed: true,
      contextGraphResultCount: 2,
      contextGraphDegraded: false,
      contextGraphRootCauses: ["replay window"],
      contextGraphActions: ["set window to 420"],
    });
  });
});
