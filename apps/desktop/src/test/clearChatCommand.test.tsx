import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, act, fireEvent, waitFor } from "@testing-library/react";
import { App } from "../App";
import { useChatStore } from "../state/chatStore";
import { useOrbitalStore } from "../state/orbitalStore";
import { api } from "../services/api";

const mockSendStreamingMessage = vi.fn();

vi.mock("../hooks/useWebSocket", () => ({
  useWebSocket: () => ({
    sendStreamingMessage: mockSendStreamingMessage,
    interrupt: vi.fn(),
    isStreaming: false,
    isLoading: false,
  }),
}));

vi.mock("../hooks/useBackendStatus", () => ({
  useBackendStatus: () => ({
    connectionStatus: "CONNECTED",
    backendInfo: null,
    lastError: null,
    checkStatus: vi.fn(),
  }),
}));

vi.mock("../hooks/useWakeWord", () => ({
  useWakeWord: () => ({ listening: false }),
}));

describe("Clear Chat Local Command Handling", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    act(() => {
      useChatStore.setState({
        messages: [
          {
            id: "msg-1",
            role: "user",
            content: "Earlier user message",
            createdAt: "10:00 AM",
          },
          {
            id: "msg-2",
            role: "assistant",
            content: "Earlier assistant response",
            createdAt: "10:01 AM",
          },
        ],
        pendingConfirmations: [],
        lastError: null,
        isStreaming: false,
        isLoading: false,
      });
    });
  });

  it("intercepts 'clear chat', removes messages, displays confirmation, and does NOT call AI provider", async () => {
    const clearSpy = vi
      .spyOn(api, "clearConversationHistory")
      .mockResolvedValue({ session_id: "default-session", deleted_count: 2, status: "cleared" });

    render(<App />);

    expect(screen.getByText("Earlier user message")).toBeDefined();
    expect(screen.getByText("Earlier assistant response")).toBeDefined();

    const input = screen.getByPlaceholderText(/Type a message to MJ/i) as HTMLInputElement;
    const sendButton = screen.getByLabelText("Send message");

    await act(async () => {
      fireEvent.change(input, { target: { value: "clear chat" } });
      fireEvent.click(sendButton);
    });

    await waitFor(() => {
      expect(clearSpy).toHaveBeenCalledWith("default-session");
    });

    // AI streaming provider MUST NOT be called!
    expect(mockSendStreamingMessage).not.toHaveBeenCalled();

    // Prior messages must be removed
    expect(screen.queryByText("Earlier user message")).toBeNull();
    expect(screen.queryByText("Earlier assistant response")).toBeNull();

    // Confirmation must be displayed
    expect(screen.getByText("Chat history cleared.")).toBeDefined();

    // Input bar must remain available and cleared
    expect(input.disabled).toBe(false);
    expect(input.value).toBe("");
  });

  it("handles case variations like 'CLEAR CHAT' and 'Clear Chat History'", async () => {
    const clearSpy = vi
      .spyOn(api, "clearConversationHistory")
      .mockResolvedValue({ session_id: "default-session", deleted_count: 2, status: "cleared" });

    render(<App />);

    const input = screen.getByPlaceholderText(/Type a message to MJ/i) as HTMLInputElement;
    const sendButton = screen.getByLabelText("Send message");

    await act(async () => {
      fireEvent.change(input, { target: { value: "CLEAR CHAT" } });
      fireEvent.click(sendButton);
    });

    await waitFor(() => {
      expect(clearSpy).toHaveBeenCalledWith("default-session");
    });

    expect(mockSendStreamingMessage).not.toHaveBeenCalled();
    expect(screen.getByText("Chat history cleared.")).toBeDefined();
  });

  it("preserves Orbital configuration and task state intact when clearing chat", async () => {
    vi.spyOn(api, "clearConversationHistory").mockResolvedValue({
      session_id: "default-session",
      deleted_count: 2,
      status: "cleared",
    });

    const initialOrbConfig = { ...useOrbitalStore.getState().config };
    const taskState = { taskId: "task-123", status: "RUNNING", summary: "Scanning" };

    act(() => {
      useChatStore.setState({ activeAgentTask: taskState });
    });

    render(<App />);

    const input = screen.getByPlaceholderText(/Type a message to MJ/i) as HTMLInputElement;
    const sendButton = screen.getByLabelText("Send message");

    await act(async () => {
      fireEvent.change(input, { target: { value: "clear conversation" } });
      fireEvent.click(sendButton);
    });

    await waitFor(() => {
      expect(screen.getByText("Chat history cleared.")).toBeDefined();
    });

    // Orbital configuration must be identical
    expect(useOrbitalStore.getState().config).toEqual(initialOrbConfig);

    // Active task state must be identical
    expect(useChatStore.getState().activeAgentTask).toEqual(taskState);
  });

  it("routes normal messages to AI provider without clearing chat", async () => {
    const clearSpy = vi.spyOn(api, "clearConversationHistory");

    render(<App />);

    const input = screen.getByPlaceholderText(/Type a message to MJ/i) as HTMLInputElement;
    const sendButton = screen.getByLabelText("Send message");

    await act(async () => {
      fireEvent.change(input, { target: { value: "Explain gravity in simple terms" } });
      fireEvent.click(sendButton);
    });

    expect(clearSpy).not.toHaveBeenCalled();
    expect(mockSendStreamingMessage).toHaveBeenCalledWith("Explain gravity in simple terms");
    expect(screen.getByText("Earlier user message")).toBeDefined();
  });

  it("shows meaningful error and does NOT call AI provider if clearing fails", async () => {
    vi.spyOn(api, "clearConversationHistory").mockRejectedValue(new Error("Network disconnect"));

    render(<App />);

    const input = screen.getByPlaceholderText(/Type a message to MJ/i) as HTMLInputElement;
    const sendButton = screen.getByLabelText("Send message");

    await act(async () => {
      fireEvent.change(input, { target: { value: "clear chat" } });
      fireEvent.click(sendButton);
    });

    await waitFor(() => {
      expect(useChatStore.getState().lastError).toBe("Unable to clear chat history.");
    });

    // Must NOT fall back to calling AI provider!
    expect(mockSendStreamingMessage).not.toHaveBeenCalled();
  });

  it("clears chat, triggers task observer refresh, and keeps legitimate active tasks visible", async () => {
    vi.spyOn(api, "clearConversationHistory").mockResolvedValue({
      session_id: "default-session",
      deleted_count: 2,
      status: "cleared",
    });

    const activeTask = {
      id: "task:active_run",
      kind: "failed_task" as const,
      title: "Failed task",
      detail: "Genuinely failed task waiting retry",
      severity: "warning" as const,
      action: "retry_task" as const,
      action_target: "active_run",
    };

    const getSuggestionsSpy = vi.spyOn(api, "getSuggestions").mockResolvedValue({
      enabled: true,
      suggestions: [activeTask],
    });

    render(<App />);

    const input = screen.getByPlaceholderText(/Type a message to MJ/i) as HTMLInputElement;
    const sendButton = screen.getByLabelText("Send message");

    await act(async () => {
      fireEvent.change(input, { target: { value: "clear chat" } });
      fireEvent.click(sendButton);
    });

    await waitFor(() => {
      expect(screen.getByText("Chat history cleared.")).toBeDefined();
    });

    // Task observer must have been called/refreshed
    await waitFor(() => {
      expect(getSuggestionsSpy).toHaveBeenCalled();
    });

    // Legitimate active task card remains visible
    expect(screen.getByText("Genuinely failed task waiting retry")).toBeDefined();
  });
});
