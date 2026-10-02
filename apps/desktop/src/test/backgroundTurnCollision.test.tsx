/**
 * Regression tests for background turns colliding with the answer on screen.
 *
 * The engine forwards EVERY execution event onto this socket, including turns the user never
 * started - an expired confirmation announces itself with a synthetic `resume-*` request id. The
 * hook used to treat any RESPONSE_START as "the answer now being shown", so a background notice
 * took over the active request pointer (which the stop button reads) and every agent event landed
 * on one global task card, so a background run's progress overwrote or wiped the live turn's.
 */

import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useChatStore } from "../state/chatStore";

const handlers = new Set<(message: unknown) => void>();
const statusHandlers = new Set<(status: string) => void>();
const sendUserInput = vi.fn<(text: string) => string>();
const sendInterrupt = vi.fn<(requestId: string) => void>();

vi.mock("../services/auth", () => ({
  initSessionAuth: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("../services/websocket", () => ({
  wsService: {
    connect: vi.fn(),
    ensureConnected: vi.fn(),
    disconnect: vi.fn(),
    getStatus: vi.fn(() => "CONNECTED"),
    whenOpen: vi.fn(() => Promise.resolve()),
    sendUserInput: (text: string) => sendUserInput(text),
    sendInterrupt: (requestId: string) => sendInterrupt(requestId),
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
const BACKGROUND = "resume-abc123";

/** Pushes a server message the way the socket would. */
function emit(message: Record<string, unknown>): void {
  act(() => {
    handlers.forEach((handler) => handler(message));
  });
}

function assistantBubbles() {
  return useChatStore
    .getState()
    .messages.filter((m) => m.role === "assistant")
    .map((m) => ({ id: m.id, content: m.content, isStreaming: m.isStreaming }));
}

describe("background turns cannot take over the answer on screen", () => {
  beforeEach(async () => {
    handlers.clear();    statusHandlers.clear();
    sendUserInput.mockReset();
    sendInterrupt.mockReset();
    sendUserInput.mockReturnValue(MINE);
    useChatStore.getState().clearMessages();
    useChatStore.setState({ isStreaming: false, isLoading: false, activeAgentTask: null });
  });

  async function startTurn(text = "hello") {
    const { result } = renderHook(() => useWebSocket());
    await act(async () => {
      result.current.sendStreamingMessage(text);
    });
    emit({ type: "RESPONSE_START", request_id: MINE });
    emit({ type: "TEXT_DELTA", request_id: MINE, content: "The answer so far" });
    // `interrupt` is a stable callback reading a ref, so a value captured here still acts on the
    // current turn - which is exactly what this test is checking.
    return result.current;
  }

  it("a background turn starting mid-answer does not become the answer", async () => {
    await startTurn();

    emit({ type: "RESPONSE_START", request_id: BACKGROUND });
    emit({ type: "TEXT_DELTA", request_id: BACKGROUND, content: "unrelated notice" });

    // Only our own bubble, and only our own text in it.
    expect(assistantBubbles()).toEqual([
      { id: MINE, content: "The answer so far", isStreaming: true },
    ]);
  });

  it("the stop button still targets the user's turn after a background start", async () => {
    const hook = await startTurn();

    emit({ type: "RESPONSE_START", request_id: BACKGROUND });

    act(() => {
      hook.interrupt();
    });

    // If the background turn had taken the pointer, this would be BACKGROUND and the user's
    // answer would keep running after they asked it to stop.
    expect(sendInterrupt).toHaveBeenCalledWith(MINE);
  });

  it("a background turn finishing does not end the live answer", async () => {
    await startTurn();

    emit({ type: "RESPONSE_START", request_id: BACKGROUND });
    emit({ type: "RESPONSE_COMPLETE", request_id: BACKGROUND });

    const state = useChatStore.getState();
    expect(state.isStreaming).toBe(true);
    expect(assistantBubbles()).toEqual([
      { id: MINE, content: "The answer so far", isStreaming: true },
    ]);
  });

  it("a background turn's progress does not overwrite the live task card", async () => {
    await startTurn();
    emit({ type: "AGENT_STARTED", request_id: MINE, agent_run_id: "run-mine", task_id: "task-mine" });
    emit({
      type: "AGENT_STEP_COMPLETED",
      request_id: MINE,
      agent_run_id: "run-mine",
      completed_steps: 2,
      total_steps: 5,
    });

    emit({
      type: "AGENT_STARTED",
      request_id: BACKGROUND,
      agent_run_id: "run-background",
      task_id: "task-background",
    });

    const card = useChatStore.getState().activeAgentTask;
    expect(card?.taskId).toBe("task-mine");
    expect(card?.completedSteps).toBe(2);
  });

  it("a background run finishing does not wipe the live task card", async () => {
    await startTurn();
    emit({ type: "AGENT_STARTED", request_id: MINE, agent_run_id: "run-mine", task_id: "task-mine" });

    emit({
      type: "AGENT_COMPLETED",
      request_id: BACKGROUND,
      agent_run_id: "run-background",
    });

    expect(useChatStore.getState().activeAgentTask?.taskId).toBe("task-mine");
  });

  it("our own run finishing does clear the card", async () => {
    await startTurn();
    emit({ type: "AGENT_STARTED", request_id: MINE, agent_run_id: "run-mine", task_id: "task-mine" });

    emit({ type: "AGENT_COMPLETED", request_id: MINE, agent_run_id: "run-mine" });

    expect(useChatStore.getState().activeAgentTask).toBeNull();
  });

  it("a card shown for a run the client could not identify is still cleared when work finishes", async () => {
    // TOOL_STARTED carries no agent_run_id at all - the engine's ToolExecutionStartedEvent has only
    // task_id, step_id, call_id and tool_name. So it fills the card while leaving the tracked run id
    // unset, and the terminal event that follows cannot match it. The result is a card that says MJ is
    // still working long after the work finished.
    const { result } = renderHook(() => useWebSocket());
    await act(async () => {
      result.current.sendStreamingMessage("review the project");
    });
    emit({ type: "RESPONSE_START", request_id: MINE });
    emit({ type: "RESPONSE_COMPLETE", request_id: MINE });

    // The chat is idle now, so this tool event is shown - exactly as it would be for a real turn.
    emit({ type: "TOOL_STARTED", task_id: "task-mine", step_id: "step-1", tool_name: "browser.open" });
    expect(useChatStore.getState().activeAgentTask?.taskId).toBe("task-mine");

    // The run finishes, and reports which run it was - but the client never learned that id.
    emit({ type: "AGENT_COMPLETED", agent_run_id: "run-mine", task_id: "task-mine" });

    expect(useChatStore.getState().activeAgentTask).toBeNull();
  });
});

describe("background turns are still shown when nothing else is happening", () => {
  beforeEach(() => {
    handlers.clear();    statusHandlers.clear();
    sendUserInput.mockReset();
    sendInterrupt.mockReset();
    useChatStore.getState().clearMessages();
    useChatStore.setState({ isStreaming: false, isLoading: false, activeAgentTask: null });
  });

  it("a background notice arriving while idle gets its own bubble", () => {
    renderHook(() => useWebSocket());

    emit({ type: "RESPONSE_START", request_id: BACKGROUND });
    emit({ type: "TEXT_DELTA", request_id: BACKGROUND, content: "That confirmation expired." });
    emit({ type: "RESPONSE_COMPLETE", request_id: BACKGROUND });

    // Dropping these silently would lose information the user needs - the fix is that they must
    // not arrive ON TOP of a live answer, not that they must never arrive.
    expect(assistantBubbles()).toEqual([
      { id: BACKGROUND, content: "That confirmation expired.", isStreaming: false },
    ]);
    expect(useChatStore.getState().isStreaming).toBe(false);
  });
});

describe("our own turn reports its own completion", () => {
  beforeEach(() => {
    handlers.clear();    statusHandlers.clear();
    sendUserInput.mockReset();
    sendUserInput.mockReturnValue(MINE);
    useChatStore.getState().clearMessages();
    useChatStore.setState({ isStreaming: false, isLoading: false, activeAgentTask: null });
  });

  it("clears the streaming state when our turn completes", async () => {
    const { result } = renderHook(() => useWebSocket());
    await act(async () => {
      result.current.sendStreamingMessage("hello");
    });
    emit({ type: "RESPONSE_START", request_id: MINE });
    emit({ type: "TEXT_DELTA", request_id: MINE, content: "Done." });
    emit({ type: "RESPONSE_COMPLETE", request_id: MINE });

    expect(useChatStore.getState().isStreaming).toBe(false);
    expect(assistantBubbles()).toEqual([{ id: MINE, content: "Done.", isStreaming: false }]);
  });

  it("releases the composer when our turn completes without ever streaming text", async () => {
    // The engine only sends RESPONSE_START once there is text, so a turn that answers with nothing
    // never opens a bubble. Without this the composer stays stuck on "working" forever.
    const { result } = renderHook(() => useWebSocket());
    await act(async () => {
      result.current.sendStreamingMessage("hello");
    });
    expect(useChatStore.getState().isLoading).toBe(true);

    emit({ type: "RESPONSE_COMPLETE", request_id: MINE });

    expect(useChatStore.getState().isLoading).toBe(false);
  });

  it("paints an error onto our own bubble, not onto a background one", async () => {
    const { result } = renderHook(() => useWebSocket());
    await act(async () => {
      result.current.sendStreamingMessage("hello");
    });
    emit({ type: "RESPONSE_START", request_id: MINE });
    emit({ type: "TEXT_DELTA", request_id: MINE, content: "Partial answer" });

    emit({
      type: "ERROR",
      request_id: BACKGROUND,
      error: { code: "INTERNAL", message: "background turn blew up" },
    });

    // The user's partially-streamed answer must survive a failure that belongs to another turn.
    expect(assistantBubbles()).toEqual([
      { id: MINE, content: "Partial answer", isStreaming: true },
    ]);
  });
});
