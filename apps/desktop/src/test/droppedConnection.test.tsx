/**
 * A dropped connection must not leave the app locked.
 *
 * Nothing in the streaming flags was cleared by anything except a server message. If the socket died
 * mid-turn - engine restarted, machine slept, network blip - `isStreaming` stayed true for good: the
 * composer stayed disabled, Stop aimed at a request that no longer existed, and every later message
 * was silently discarded. Restarting the app was the only way out, and the user was given no reason.
 *
 * A reconnect does not clear it either, so the lock outlived the connection that caused it.
 */

import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useChatStore } from "../state/chatStore";

const handlers = new Set<(message: unknown) => void>();
const statusHandlers = new Set<(status: string) => void>();
const sendUserInput = vi.fn<(text: string) => string>();

vi.mock("../services/auth", () => ({
  initSessionAuth: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("../services/websocket", () => ({
  wsService: {
    connect: vi.fn(),
    ensureConnected: vi.fn(),
    disconnect: vi.fn(),
    whenOpen: vi.fn(() => Promise.resolve()),
    sendUserInput: (text: string) => sendUserInput(text),
    sendInterrupt: vi.fn(),
    onMessage: (handler: (message: unknown) => void) => {
      handlers.add(handler);
      return () => handlers.delete(handler);
    },
    onStatusChange: (handler: (status: string) => void) => {
      statusHandlers.add(handler);
      return () => statusHandlers.delete(handler);
    },
  },
}));

import { useWebSocket } from "../hooks/useWebSocket";

const MINE = "req-mine-1";

function emit(message: Record<string, unknown>): void {
  act(() => {
    handlers.forEach((handler) => handler(message));
  });
}

function emitStatus(status: string): void {
  act(() => {
    statusHandlers.forEach((handler) => handler(status));
  });
}

describe("a dropped connection releases the UI", () => {
  beforeEach(() => {
    handlers.clear();
    statusHandlers.clear();
    sendUserInput.mockReset();
    sendUserInput.mockReturnValue(MINE);
    useChatStore.getState().clearMessages();
    useChatStore.setState({
      isStreaming: false,
      isLoading: false,
      activeAgentTask: null,
      lastError: null,
      connectionStatus: "CONNECTED",
    } as never);
  });

  async function startTurn() {
    const { result } = renderHook(() => useWebSocket());
    await act(async () => {
      result.current.sendStreamingMessage("review the whole project");
    });
    emit({ type: "RESPONSE_START", request_id: MINE });
    emit({ type: "TEXT_DELTA", request_id: MINE, content: "Starting the review" });
    // The hook's own API, not the render result - `sendStreamingMessage` is what the composer calls.
    return result.current;
  }

  it("stops streaming when the socket drops mid-answer", async () => {
    await startTurn();
    expect(useChatStore.getState().isStreaming).toBe(true);

    emitStatus("DISCONNECTED");

    expect(useChatStore.getState().isStreaming).toBe(false);
  });

  it("says why, rather than leaving the user to guess", async () => {
    await startTurn();

    emitStatus("DISCONNECTED");

    expect(useChatStore.getState().lastError).toMatch(/lost connection/i);
  });

  it("closes the half-finished bubble instead of leaving it streaming for ever", async () => {
    await startTurn();

    emitStatus("DISCONNECTED");

    const bubble = useChatStore.getState().messages.find((m) => m.id === MINE);
    expect(bubble?.isStreaming).toBe(false);
    // The text received before the drop is kept; it is not thrown away with the connection.
    expect(bubble?.content).toBe("Starting the review");
  });

  it("clears exactly what the composer checks before refusing to send", async () => {
    await startTurn();

    emitStatus("DISCONNECTED");

    // `sendStreamingMessage` returns early when either of these is set, and the composer is
    // disabled off the same two. Asserting on the state rather than on a second send is deliberate:
    // the send path closes over these values at render time, so proving the flags are down is what
    // actually releases the input once the component re-renders.
    const state = useChatStore.getState();
    expect(state.isLoading).toBe(false);
    expect(state.isStreaming).toBe(false);
  });

  it("clears a task card left showing by the run that was interrupted", async () => {
    await startTurn();
    emit({ type: "AGENT_STARTED", request_id: MINE, agent_run_id: "run-mine", task_id: "task-mine" });
    expect(useChatStore.getState().activeAgentTask?.taskId).toBe("task-mine");

    emitStatus("DISCONNECTED");

    expect(useChatStore.getState().activeAgentTask).toBeNull();
  });

  it("leaves a finished conversation alone", () => {
    renderHook(() => useWebSocket());
    emitStatus("DISCONNECTED");

    // Nothing was in flight, so there is nothing to release and nothing to apologise for.
    expect(useChatStore.getState().lastError).toBeNull();
    expect(useChatStore.getState().isStreaming).toBe(false);
  });

  it("does not release a turn that is still running when the status is not a disconnect", async () => {
    await startTurn();

    emitStatus("CONNECTED");

    expect(useChatStore.getState().isStreaming).toBe(true);
  });
});

/**
 * The socket's complaint about itself has to be taken back when the socket returns.
 *
 * Nothing else can clear it: the health poll used to wipe every error in the shared slot on its way
 * past, and having stopped doing that, a banner left saying the app is still reconnecting would sit
 * there saying something untrue after the socket was back.
 */
describe("the socket's own complaint, and only that one", () => {
  beforeEach(() => {
    handlers.clear();
    statusHandlers.clear();
    sendUserInput.mockReset();
    sendUserInput.mockReturnValue(MINE);
    useChatStore.getState().clearMessages();
    useChatStore.setState({
      isStreaming: false,
      isLoading: false,
      activeAgentTask: null,
      lastError: null,
      connectionStatus: "CONNECTED",
    } as never);
  });

  async function startTurn() {
    const { result } = renderHook(() => useWebSocket());
    await act(async () => {
      result.current.sendStreamingMessage("review the whole project");
    });
    emit({ type: "RESPONSE_START", request_id: MINE });
    emit({ type: "TEXT_DELTA", request_id: MINE, content: "Starting the review" });
  }

  it("is taken down when the socket comes back", async () => {
    await startTurn();
    emitStatus("DISCONNECTED");
    expect(useChatStore.getState().lastError).toMatch(/lost connection/i);

    emitStatus("CONNECTED");

    expect(useChatStore.getState().lastError).toBeNull();
  });

  it("does not take down an error something else reported while it was away", async () => {
    await startTurn();
    emitStatus("DISCONNECTED");

    // What App writes when the engine refuses to clear the conversation (App.tsx:97).
    act(() => {
      useChatStore.getState().setError("Unable to clear chat history.");
    });

    emitStatus("CONNECTED");

    expect(useChatStore.getState().lastError).toBe("Unable to clear chat history.");
  });
});