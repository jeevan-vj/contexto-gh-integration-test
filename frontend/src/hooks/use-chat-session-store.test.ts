import { beforeEach, describe, expect, it, vi } from "vitest";

const getChatSession = vi.fn();
const listSessionMessages = vi.fn();

vi.mock("@/lib/api-client", () => ({
  createChatSession: vi.fn(),
  deleteChatSession: vi.fn(),
  getChatSession: (...args: unknown[]) => getChatSession(...args),
  listSessionMessages: (...args: unknown[]) => listSessionMessages(...args),
  listChatSessions: vi.fn(),
  resolveSession: vi.fn(),
  updateChatSession: vi.fn(),
}));

describe("useChatSessionStore.selectSession", () => {
  beforeEach(() => {
    vi.resetModules();
    getChatSession.mockReset();
    listSessionMessages.mockReset();
  });

  it("falls back to session detail messages when pagination endpoint fails", async () => {
    const detail = {
      id: 22,
      scope_mode: "scoped" as const,
      tenant_id: 1,
      project_id: 1,
      title: "What are the known...",
      is_resolved: false,
      in_memory: false,
      created_at: "2026-08-14T00:00:00Z",
      updated_at: "2026-08-14T00:00:00Z",
      messages: [
        {
          id: 1,
          role: "user" as const,
          content: "What are the known issues?",
          created_at: "2026-08-14T00:00:00Z",
        },
        {
          id: 2,
          role: "assistant" as const,
          content: "Here are the known issues.",
          created_at: "2026-08-14T00:00:01Z",
        },
      ],
    };
    getChatSession.mockResolvedValue(detail);
    listSessionMessages.mockRejectedValue(new Error("Not Found"));

    const { useChatSessionStore } = await import("@/hooks/use-chat-session-store");
    useChatSessionStore.setState({
      sessions: [],
      currentSession: null,
      hasMore: false,
      nextBeforeId: null,
      loading: false,
      error: "",
    });

    await useChatSessionStore.getState().selectSession(22);

    const state = useChatSessionStore.getState();
    expect(state.currentSession?.id).toBe(22);
    expect(state.currentSession?.messages).toHaveLength(2);
    expect(state.currentSession?.messages[0]?.content).toBe("What are the known issues?");
    expect(state.hasMore).toBe(false);
    expect(state.error).toBe("");
  });

  it("prefers paginated messages when the endpoint succeeds", async () => {
    const detail = {
      id: 22,
      scope_mode: "scoped" as const,
      tenant_id: 1,
      project_id: 1,
      title: "What are the known...",
      is_resolved: false,
      in_memory: false,
      created_at: "2026-08-14T00:00:00Z",
      updated_at: "2026-08-14T00:00:00Z",
      messages: [
        {
          id: 99,
          role: "user" as const,
          content: "stale full dump",
          created_at: "2026-08-14T00:00:00Z",
        },
      ],
    };
    getChatSession.mockResolvedValue(detail);
    listSessionMessages.mockResolvedValue({
      messages: [
        {
          id: 1,
          role: "user",
          content: "paged user",
          created_at: "2026-08-14T00:00:00Z",
        },
        {
          id: 2,
          role: "assistant",
          content: "paged assistant",
          created_at: "2026-08-14T00:00:01Z",
        },
      ],
      has_more: true,
      next_before_id: 1,
    });

    const { useChatSessionStore } = await import("@/hooks/use-chat-session-store");
    useChatSessionStore.setState({
      sessions: [],
      currentSession: null,
      hasMore: false,
      nextBeforeId: null,
      loading: false,
      error: "",
    });

    await useChatSessionStore.getState().selectSession(22);

    const state = useChatSessionStore.getState();
    expect(state.currentSession?.messages).toHaveLength(2);
    expect(state.currentSession?.messages[0]?.content).toBe("paged user");
    expect(state.hasMore).toBe(true);
    expect(state.nextBeforeId).toBe(1);
  });
});

describe("useChatSessionStore.hydrationVersion", () => {
  const session = {
    id: 22,
    scope_mode: "scoped" as const,
    tenant_id: 1,
    project_id: 1,
    title: "Payments",
    is_resolved: false,
    in_memory: false,
    created_at: "2026-08-14T00:00:00Z",
    updated_at: "2026-08-14T00:00:00Z",
    messages: [{ id: 5, role: "user" as const, content: "q", created_at: "2026-08-14T00:00:00Z" }],
  };

  beforeEach(() => {
    vi.resetModules();
    listSessionMessages.mockReset();
  });

  async function loadStore() {
    const { useChatSessionStore } = await import("@/hooks/use-chat-session-store");
    useChatSessionStore.setState({ currentSession: session, hasMore: true, nextBeforeId: 5, hydrationVersion: 0 });
    return useChatSessionStore;
  }

  it("applyDoneSessionUpdate does not bump hydrationVersion", async () => {
    const store = await loadStore();
    store.getState().applyDoneSessionUpdate(
      { session: { id: 22, title: "Payments", updated_at: "2026-08-14T00:01:00Z" } } as never,
      [{ id: 6, role: "assistant", content: "a", created_at: "2026-08-14T00:01:00Z", parent_message_id: null, reply_count: 0 }]
    );
    expect(store.getState().currentSession?.messages).toHaveLength(2);
    expect(store.getState().hydrationVersion).toBe(0);
  });

  it("loadOlderMessages bumps hydrationVersion", async () => {
    listSessionMessages.mockResolvedValue({
      messages: [{ id: 4, role: "assistant", content: "older", created_at: "2026-08-13T00:00:00Z" }],
      has_more: false,
      next_before_id: null,
    });
    const store = await loadStore();
    await store.getState().loadOlderMessages();
    expect(store.getState().currentSession?.messages.map((message) => message.id)).toEqual([4, 5]);
    expect(store.getState().hydrationVersion).toBe(1);
  });
});
