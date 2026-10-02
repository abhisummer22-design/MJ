/**
 * The reload that follows a reconnect must not leave the app claiming to still be answering.
 *
 * The app re-reads the conversation from the engine whenever the engine appears or comes back, and
 * `loadMessages` replaced the transcript wholesale. A turn that was mid-answer when that happened
 * was thrown away with nothing to show for it: the bubble vanished, `isStreaming` stayed true, every
 * later delta for that request landed on a message that no longer existed and was discarded, and the
 * composer stayed locked on a turn that could never finish.
 *
 * A turn in flight is the one thing the engine's copy of the conversation cannot have: it writes a
 * reply only once it has finished writing it (`ws.py:194-220`), so mid-answer there is a question and
 * nothing else. These tests drive the real App, the real store and the real socket handler, and hand
 * the reload exactly what the engine would hand it.
 */

import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { api } from "../services/api";
import { useChatStore } from "../state/chatStore";
import { useWebSocket } from "../hooks/useWebSocket";
import type { ChatMessage } from "../types/api";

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

vi.mock("../hooks/useWakeWord", () => ({
  useWakeWord: () => ({ listening: false }),
}));

const REQ = "req-7f3a2b";
const QUESTION = "review the whole project";
const FIRST_WORDS = "Starting the review";

/** `GET /health` and `GET /status` as the engine answers them (health.py:16-21, status.py:41-46). */
const HEALTHY = { status: "ok", service: "mj-engine" };
const ENGINE_STATUS = {
  service: "mj-engine",
  environment: "development",
  status: "ready",
  ai_configured: true,
  ai_reachable: true,
};

/**
 * The conversation as `GET /sessions/{id}/messages` hands it over and the API client maps it
 * (`api.ts:137-146`): the question the engine persisted before it started answering, under
 * `usr-<request_id>` (`ws.py:441-452`), and no assistant row at all - that only appears once the turn
 * is complete (`ws.py:656-661`). Each row is written the way the engine writes it, not invented.
 */
const engineHistoryMidAnswer = (): ChatMessage[] => [
  {
    id: `usr-${REQ}`,
    role: "user",
    content: QUESTION,
    createdAt: "10:00 AM",
    isStreaming: false,
  },
];

function emit(message: Record<string, unknown>): void {
  act(() => {
    handlers.forEach((handler) => handler(message));
  });
}

/**
 * The rule the reload has to leave behind: nothing may claim that work is in progress when there is
 * no longer anything on screen that the work would be going into.
 */
function expectNoDanglingStream(): void {
  const { isStreaming, streamingMessageId, messages } = useChatStore.getState();
  if (!isStreaming) {
    return;
  }
  expect(streamingMessageId).not.toBeNull();
  expect(messages.some((m) => m.id === streamingMessageId)).toBe(true);
}

/** Everything `sendStreamingMessage` checks before refusing to send, and the composer is disabled on. */
function expectComposerReleased(): void {
  const { isStreaming, isLoading } = useChatStore.getState();
  expect({ isStreaming, isLoading }).toEqual({ isStreaming: false, isLoading: false });
}

function resetStore(): void {
  handlers.clear();
  statusHandlers.clear();
  sendUserInput.mockReset();
  sendUserInput.mockReturnValue(REQ);
  act(() => {
    useChatStore.getState().clearMessages();
  });
  useChatStore.setState({
    isStreaming: false,
    isLoading: false,
    activeAgentTask: null,
    lastError: null,
    connectionStatus: "CONNECTED",
    pendingConfirmations: [],
  } as never);
  vi.spyOn(api, "getHealth").mockResolvedValue(HEALTHY);
  vi.spyOn(api, "getStatus").mockResolvedValue(ENGINE_STATUS);
  vi.spyOn(api, "getPendingConfirmations").mockResolvedValue([]);
}

describe("the reload that a reconnect brings, landing on a turn in flight", () => {
  beforeEach(resetStore);

  /**
   * Mounts the real App with the conversation read still in flight, opens an answer over the socket
   * while it waits, then lets the read land - which is what happens when the app comes back to a
   * turn it was part-way through.
   */
  async function reconnectMidAnswer() {
    let answer: (history: ChatMessage[]) => void = () => undefined;
    const history = vi.spyOn(api, "getConversationHistory").mockReturnValue(
      new Promise<ChatMessage[]>((resolve) => {
        answer = resolve;
      })
    );

    render(<App />);
    await waitFor(() => {
      expect(history).toHaveBeenCalled();
    });

    // The engine's own messages, in the shape it sends them (ws.py:63-76).
    emit({ type: "RESPONSE_START", request_id: REQ });
    emit({ type: "TEXT_DELTA", request_id: REQ, content: FIRST_WORDS });
    expect(useChatStore.getState().isStreaming).toBe(true);

    await act(async () => {
      answer(engineHistoryMidAnswer());
    });
  }

  it("leaves nothing claiming work in progress", async () => {
    await reconnectMidAnswer();

    expectNoDanglingStream();
    expectComposerReleased();
  });

  it("keeps the part of the answer the person had already read", async () => {
    await reconnectMidAnswer();

    // The engine's copy of the question is taken as it is; the half-answer the engine never wrote
    // down is the app's to keep.
    expect(useChatStore.getState().messages.map((m) => m.id)).toEqual([`usr-${REQ}`, REQ]);
    const partial = useChatStore.getState().messages.find((m) => m.id === REQ);
    expect(partial?.content).toBe(FIRST_WORDS);
    expect(partial?.isStreaming).toBe(false);
  });

  it("does not silently drop the rest of the turn that arrives after it", async () => {
    await reconnectMidAnswer();

    emit({ type: "TEXT_DELTA", request_id: REQ, content: ", and here is what I found." });

    const bubble = useChatStore.getState().messages.find((m) => m.id === REQ);
    expect(bubble?.content).toBe(`${FIRST_WORDS}, and here is what I found.`);
    // Nothing is in flight any more, whatever arrives: the turn the composer is waiting on is over.
    expectNoDanglingStream();
    expectComposerReleased();
  });

  it("lets the turn close normally instead of leaving a flag nothing will ever clear", async () => {
    await reconnectMidAnswer();

    emit({ type: "RESPONSE_COMPLETE", request_id: REQ });

    expectNoDanglingStream();
    expectComposerReleased();
  });

  it("says why, rather than leaving a truncated answer to be guessed at", async () => {
    await reconnectMidAnswer();

    expect(useChatStore.getState().lastError).toMatch(/cut short|interrupted/i);
    // And it is said where the user is already looking for problems: in the banner.
    expect(screen.getByRole("alert")).toHaveTextContent(/cut short|interrupted/i);
  });
});

describe("the reload itself", () => {
  beforeEach(resetStore);

  /** Opens a turn the way the socket does, so the store is in a state the engine can produce. */
  function startTurn(): void {
    act(() => {
      useChatStore.getState().startStreamingAssistantMessage(REQ);
      useChatStore.getState().appendStreamingDelta(REQ, FIRST_WORDS);
    });
  }

  it("takes the engine's finished answer when it already has one, rather than carrying a partial over", () => {
    startTurn();
    // Not what the engine does today - it writes `asst-<request_id>` - but the one case where the
    // reload and the in-flight turn do share an id, and the finished answer is the better copy.
    act(() => {
      useChatStore.getState().loadMessages([
        { id: `usr-${REQ}`, role: "user", content: QUESTION, createdAt: "10:00 AM", isStreaming: false },
        { id: REQ, role: "assistant", content: `${FIRST_WORDS} - finished.`, createdAt: "10:01 AM" },
      ]);
    });

    const state = useChatStore.getState();
    expect(state.messages.filter((m) => m.id === REQ)).toHaveLength(1);
    expect(state.messages.find((m) => m.id === REQ)?.content).toBe(`${FIRST_WORDS} - finished.`);
    expectNoDanglingStream();
    expectComposerReleased();
  });

  it("is still exactly the engine's copy when nothing was in flight", () => {
    act(() => {
      useChatStore.getState().addMessage("user", "a stale question from before");
    });

    act(() => {
      useChatStore.getState().loadMessages(engineHistoryMidAnswer());
    });

    // Nothing streaming means nothing to reconcile: the engine's list wins outright.
    expect(useChatStore.getState().messages.map((m) => m.id)).toEqual([`usr-${REQ}`]);
    expect(useChatStore.getState().lastError).toBeNull();
  });
});

describe("a turn the socket handler owns, across the reload", () => {
  beforeEach(resetStore);

  it("leaves the socket's own view of the turn consistent with what the store shows", async () => {
    const { result } = renderHook(() => useWebSocket());
    await act(async () => {
      result.current.sendStreamingMessage(QUESTION);
    });
    emit({ type: "RESPONSE_START", request_id: REQ });
    emit({ type: "TEXT_DELTA", request_id: REQ, content: FIRST_WORDS });

    act(() => {
      useChatStore.getState().loadMessages(engineHistoryMidAnswer());
    });

    expectNoDanglingStream();
    expectComposerReleased();

    // The composer is usable again: a second message is sent rather than quietly refused.
    await act(async () => {
      result.current.sendStreamingMessage("and the tests?");
    });
    expect(sendUserInput).toHaveBeenCalledTimes(2);
  });
});