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
      ai_configured: false,
    });
    expect(useChatStore.getState().backendInfo?.service).toBe("mj-engine");
  });
});
