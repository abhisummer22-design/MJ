import { describe, it, expect, beforeEach } from "vitest";
import { useChatStore } from "../state/chatStore";
import type { ChatMessage } from "../types/api";

describe("History Hydration and Idempotency", () => {
  beforeEach(() => {
    useChatStore.getState().clearMessages();
  });

  it("Requirement 1: Empty conversation leaves message list at 0", () => {
    const store = useChatStore.getState();
    store.loadMessages([]);
    expect(useChatStore.getState().messages).toHaveLength(0);
  });

  it("Requirement 2: Legitimate history loads exact messages", () => {
    const mockHistory: ChatMessage[] = [
      {
        id: "msg-1",
        role: "user",
        content: "Hello MJ",
        createdAt: "10:00 AM",
      },
      {
        id: "msg-2",
        role: "assistant",
        content: "Hello! How can I help?",
        createdAt: "10:00 AM",
      },
    ];

    const store = useChatStore.getState();
    store.loadMessages(mockHistory);
    const messages = useChatStore.getState().messages;
    expect(messages).toHaveLength(2);
    expect(messages[0].content).toBe("Hello MJ");
    expect(messages[1].content).toBe("Hello! How can I help?");
  });

  it("Requirement 3: Duplicate history hydration is strictly idempotent", () => {
    const mockHistory: ChatMessage[] = [
      {
        id: "msg-1",
        role: "user",
        content: "Hello MJ",
        createdAt: "10:00 AM",
      },
    ];

    const store = useChatStore.getState();
    // Hydrate once
    store.loadMessages(mockHistory);
    // Hydrate second time (e.g. React StrictMode or remount)
    store.loadMessages(mockHistory);

    const messages = useChatStore.getState().messages;
    expect(messages).toHaveLength(1);
    expect(messages[0].id).toBe("msg-1");
  });

  it("Requirement 6: Loading empty history resets any stale messages", () => {
    const store = useChatStore.getState();
    store.addMessage("user", "stale message");
    expect(useChatStore.getState().messages).toHaveLength(1);

    // Hydrating empty server history replaces stale in-memory state
    store.loadMessages([]);
    expect(useChatStore.getState().messages).toHaveLength(0);
  });
});
