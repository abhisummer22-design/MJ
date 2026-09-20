import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, act, waitFor } from "@testing-library/react";
import { App } from "../App";
import { useChatStore } from "../state/chatStore";
import { api } from "../services/api";
import type { ConfirmationItem } from "../types/api";

// The connection the app believes it has, changed by a test to play the engine going away and coming back.
const engine = vi.hoisted(() => ({ status: "CONNECTED" }));

vi.mock("../hooks/useWebSocket", () => ({
  useWebSocket: () => ({
    sendStreamingMessage: vi.fn(),
    interrupt: vi.fn(),
    isStreaming: false,
    isLoading: false,
  }),
}));

vi.mock("../hooks/useBackendStatus", () => ({
  useBackendStatus: () => ({
    connectionStatus: engine.status,
    backendInfo: null,
    lastError: null,
    checkStatus: vi.fn(),
  }),
}));

vi.mock("../hooks/useWakeWord", () => ({
  useWakeWord: () => ({ listening: false }),
}));

const question = (id: string, title: string, minute = 1): ConfirmationItem => ({
  confirmation_id: id,
  task_id: `task-${id}`,
  step_id: "step-1",
  tool_name: "system.delete_file",
  risk_level: "HIGH",
  title,
  description: "Delete a file",
  target: "report.txt",
  status: "PENDING",
  created_at: `2026-09-20T10:${String(minute).padStart(2, "0")}:00`,
});

const showing = () => useChatStore.getState().pendingConfirmations.map((c) => c.confirmation_id);

describe("Questions waiting for an answer, as the app learns of them from the engine", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    engine.status = "CONNECTED";
    act(() => {
      useChatStore.setState({ messages: [], pendingConfirmations: [], activeAgentTask: null, lastError: null });
    });
    vi.spyOn(api, "getConversationHistory").mockResolvedValue([]);
  });

  it("shows a question that was already waiting when the app opened", async () => {
    vi.spyOn(api, "getPendingConfirmations").mockResolvedValue([question("a", "Delete report.txt")]);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Delete report.txt")).toBeDefined();
    });
    expect(showing()).toEqual(["a"]);
  });

  it("stops showing a question the engine no longer lists, even when it lists none", async () => {
    act(() => {
      useChatStore.setState({ pendingConfirmations: [question("gone", "Delete report.txt")] });
    });
    vi.spyOn(api, "getPendingConfirmations").mockResolvedValue([]);

    render(<App />);

    await waitFor(() => {
      expect(showing()).toEqual([]);
    });
  });

  it("asks again every time the engine comes back, but reads the conversation only once", async () => {
    const history = vi.spyOn(api, "getConversationHistory").mockResolvedValue([]);
    const pending = vi.spyOn(api, "getPendingConfirmations").mockResolvedValue([]);
    const { rerender } = render(<App />);
    await waitFor(() => {
      expect(pending).toHaveBeenCalledTimes(1);
    });

    engine.status = "DISCONNECTED";
    rerender(<App />);
    engine.status = "CONNECTED";
    rerender(<App />);

    await waitFor(() => {
      expect(pending).toHaveBeenCalledTimes(2);
    });
    expect(history).toHaveBeenCalledTimes(1);
  });

  it("picks up a question raised while the engine could not be heard", async () => {
    const pending = vi.spyOn(api, "getPendingConfirmations").mockResolvedValue([]);
    const { rerender } = render(<App />);
    await waitFor(() => {
      expect(pending).toHaveBeenCalledTimes(1);
    });
    engine.status = "DISCONNECTED";
    rerender(<App />);

    pending.mockResolvedValue([question("late", "Delete report.txt")]);
    engine.status = "CONNECTED";
    rerender(<App />);

    await waitFor(() => {
      expect(showing()).toEqual(["late"]);
    });
  });

  it("keeps a question that reached the app while it was still asking", async () => {
    let answer: (items: ConfirmationItem[]) => void = () => undefined;
    const pending = vi.spyOn(api, "getPendingConfirmations").mockReturnValue(
      new Promise<ConfirmationItem[]>((resolve) => {
        answer = resolve;
      })
    );
    render(<App />);
    await waitFor(() => {
      expect(pending).toHaveBeenCalled();
    });

    // Raised after the engine made the list, so the list cannot contain it; it arrives over the socket.
    act(() => {
      useChatStore.getState().addConfirmation(question("fresh", "Delete report.txt"));
    });
    await act(async () => {
      answer([]);
    });

    expect(showing()).toEqual(["fresh"]);
  });

  it("leaves what is showing alone when the engine cannot be asked", async () => {
    const shown = question("a", "Delete report.txt");
    act(() => {
      useChatStore.setState({ pendingConfirmations: [shown] });
    });
    const pending = vi.spyOn(api, "getPendingConfirmations").mockRejectedValue(new Error("Backend offline"));

    render(<App />);
    await waitFor(() => {
      expect(pending).toHaveBeenCalled();
    });
    await act(async () => {});

    expect(useChatStore.getState().pendingConfirmations).toEqual([shown]);
  });

  it("ignores an answer that comes after the engine went away again", async () => {
    let answer: (items: ConfirmationItem[]) => void = () => undefined;
    const pending = vi.spyOn(api, "getPendingConfirmations").mockReturnValue(
      new Promise<ConfirmationItem[]>((resolve) => {
        answer = resolve;
      })
    );
    const { rerender } = render(<App />);
    await waitFor(() => {
      expect(pending).toHaveBeenCalled();
    });

    engine.status = "DISCONNECTED";
    rerender(<App />);
    await act(async () => {
      answer([question("stale", "Delete report.txt")]);
    });

    expect(showing()).toEqual([]);
  });
});
