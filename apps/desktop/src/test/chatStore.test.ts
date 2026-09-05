import { describe, it, expect, beforeEach } from "vitest";
import { useChatStore } from "../state/chatStore";

describe("useChatStore Zustand State", () => {
  beforeEach(() => {
    useChatStore.getState().clearMessages();
    useChatStore.getState().setError(null);
    useChatStore.getState().setLoading(false);
    useChatStore.getState().setConnectionStatus("CONNECTING");
    useChatStore.getState().setBackendInfo(null);
  });

  it("adds user and assistant messages to store", () => {
    const msg1 = useChatStore.getState().addMessage("user", "Hello MJ");
    expect(msg1.role).toBe("user");
    expect(msg1.content).toBe("Hello MJ");

    const msg2 = useChatStore.getState().addMessage("assistant", "Hello human");
    expect(msg2.role).toBe("assistant");
    expect(msg2.content).toBe("Hello human");

    const state = useChatStore.getState();
    expect(state.messages).toHaveLength(2);
    expect(state.messages[0].content).toBe("Hello MJ");
    expect(state.messages[1].content).toBe("Hello human");
  });

  it("loads historical messages into store", () => {
    const historical = [
      {
        id: "hist-1",
        role: "user" as const,
        content: "Old message",
        createdAt: "10:00",
      },
      {
        id: "hist-2",
        role: "assistant" as const,
        content: "Old response",
        createdAt: "10:01",
      },
    ];

    useChatStore.getState().loadMessages(historical);
    const state = useChatStore.getState();
    expect(state.messages).toHaveLength(2);
    expect(state.messages[0].id).toBe("hist-1");
    expect(state.messages[1].id).toBe("hist-2");
  });

  it("handles streaming assistant message lifecycle", () => {
    const streamId = "stream-msg-001";
    useChatStore.getState().startStreamingAssistantMessage(streamId);

    let state = useChatStore.getState();
    expect(state.isStreaming).toBe(true);
    expect(state.streamingMessageId).toBe(streamId);
    expect(state.messages).toHaveLength(1);
    expect(state.messages[0].content).toBe("");
    expect(state.messages[0].isStreaming).toBe(true);

    // Append delta chunks
    useChatStore.getState().appendStreamingDelta(streamId, "Hello");
    useChatStore.getState().appendStreamingDelta(streamId, " from");
    useChatStore.getState().appendStreamingDelta(streamId, " MJ!");

    state = useChatStore.getState();
    expect(state.messages[0].content).toBe("Hello from MJ!");

    // Finish streaming
    useChatStore.getState().finishStreaming(streamId);
    state = useChatStore.getState();
    expect(state.isStreaming).toBe(false);
    expect(state.streamingMessageId).toBeNull();
    expect(state.messages[0].isStreaming).toBe(false);
    expect(state.messages[0].content).toBe("Hello from MJ!");
  });

  it("fills an empty streaming bubble with the error on stream failure", () => {
    const streamId = "stream-msg-002";
    useChatStore.getState().startStreamingAssistantMessage(streamId);

    useChatStore.getState().finishStreamingWithError(streamId, "Stream disconnected: All connection attempts failed");

    const state = useChatStore.getState();
    expect(state.isStreaming).toBe(false);
    expect(state.streamingMessageId).toBeNull();
    expect(state.messages[0].content).toBe("⚠️ Stream disconnected: All connection attempts failed");
    expect(state.messages[0].isStreaming).toBe(false);
  });

  it("preserves already-streamed text instead of overwriting it with the error", () => {
    const streamId = "stream-msg-003";
    useChatStore.getState().startStreamingAssistantMessage(streamId);
    useChatStore.getState().appendStreamingDelta(streamId, "Partial answer");

    useChatStore.getState().finishStreamingWithError(streamId, "Stream disconnected: All connection attempts failed");

    const state = useChatStore.getState();
    expect(state.messages[0].content).toBe("Partial answer");
  });

  it("updates loading state", () => {
    expect(useChatStore.getState().isLoading).toBe(false);
    useChatStore.getState().setLoading(true);
    expect(useChatStore.getState().isLoading).toBe(true);
  });

  it("updates error state", () => {
    expect(useChatStore.getState().lastError).toBeNull();
    useChatStore.getState().setError("Network failure");
    expect(useChatStore.getState().lastError).toBe("Network failure");
  });

  it("updates connection status and backend info", () => {
    useChatStore.getState().setConnectionStatus("CONNECTED");
    expect(useChatStore.getState().connectionStatus).toBe("CONNECTED");

    useChatStore.getState().setBackendInfo({
      service: "mj-engine",
      environment: "development",
      status: "ready",
      ai_configured: true,
      ai_reachable: true,
    });
    expect(useChatStore.getState().backendInfo?.service).toBe("mj-engine");
    expect(useChatStore.getState().backendInfo?.ai_reachable).toBe(true);
  });
});
