/**
 * A health poll succeeds every five seconds, so anything it clears is gone before it is read.
 *
 * `lastError` is one slot shared by every part of the app that can fail: the WebSocket `ERROR`
 * handler, a message that could not be sent, a `/clear` that was refused, and this poll. The poll
 * ended its success path with `setError(null)`, so an engine error, a failed send or a refused
 * clear appeared and then vanished with nothing having worked.
 *
 * Clearing is still right when the engine this poll was complaining about really has come back.
 * These tests pin both directions: what the poll did not cause, it does not touch, and what it did,
 * it takes down when the engine recovers.
 */

import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { useChatStore } from "../state/chatStore";
import { useBackendStatus } from "../hooks/useBackendStatus";

vi.mock("../services/auth", () => ({
  initSessionAuth: vi.fn().mockResolvedValue(undefined),
}));

/** `GET /health` as the engine answers it (health.py:16-21). */
const HEALTHY = { status: "ok", service: "mj-engine" };

/** `GET /status` as the engine answers it (status.py:41-46). */
const ENGINE_STATUS = {
  service: "mj-engine",
  environment: "development",
  status: "ready",
  ai_configured: true,
  ai_reachable: true,
};

/** What the API client throws when the engine cannot be reached at all (api.ts:113-115). */
const ENGINE_GONE = new Error(`Backend offline. Make sure the MJ Engine is running on ${api.getBaseUrl()}`);

/** What the engine sends when a turn produced nothing (ws.py:188). */
const PROVIDER_GAVE_NOTHING = "The AI provider returned no usable content for this request.";

/** What the WebSocket handler writes when the socket drops mid-turn (useWebSocket.ts:288). */
const SOCKET_DROPPED = "Lost connection to the engine. It is reconnecting.";

/** What App writes when the engine refuses to clear the conversation (App.tsx:97). */
const CLEAR_REFUSED = "Unable to clear chat history.";

describe("the health poll and the errors it did not cause", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useChatStore.setState({ lastError: null, connectionStatus: "CONNECTING" });
    vi.spyOn(api, "getHealth").mockResolvedValue(HEALTHY);
    vi.spyOn(api, "getStatus").mockResolvedValue(ENGINE_STATUS);
  });

  /** Mounts the hook and lets the check it makes on mount settle, so tests start from a known state. */
  async function mountPoll() {
    const { result } = renderHook(() => useBackendStatus(60_000));
    await act(async () => {
      await result.current.checkStatus();
    });
    return result;
  }

  it("leaves an error the engine raised about a turn alone", async () => {
    const poll = await mountPoll();
    act(() => {
      useChatStore.getState().setError(PROVIDER_GAVE_NOTHING);
    });

    await act(async () => {
      await poll.current.checkStatus();
    });

    expect(useChatStore.getState().lastError).toBe(PROVIDER_GAVE_NOTHING);
  });

  it("leaves a message that could not be sent alone", async () => {
    const poll = await mountPoll();
    act(() => {
      useChatStore.getState().setError("Failed to send message over WebSocket");
    });

    await act(async () => {
      await poll.current.checkStatus();
    });

    expect(useChatStore.getState().lastError).toBe("Failed to send message over WebSocket");
  });

  it("leaves a refused /clear alone", async () => {
    const poll = await mountPoll();
    act(() => {
      useChatStore.getState().setError(CLEAR_REFUSED);
    });

    await act(async () => {
      await poll.current.checkStatus();
    });

    expect(useChatStore.getState().lastError).toBe(CLEAR_REFUSED);
  });

  it("leaves an error that arrived while it was down alone, even though it started the trouble", async () => {
    const poll = await mountPoll();
    vi.mocked(api.getHealth).mockRejectedValueOnce(ENGINE_GONE);

    await act(async () => {
      await poll.current.checkStatus();
    });
    expect(useChatStore.getState().lastError).toMatch(/offline/i);

    // Something else goes wrong while the engine is still away, and owns the slot from then on.
    act(() => {
      useChatStore.getState().setError(SOCKET_DROPPED);
    });

    await act(async () => {
      await poll.current.checkStatus();
    });

    // The engine is back and reachable, which says nothing about the socket or the refused clear.
    expect(useChatStore.getState().lastError).toBe(SOCKET_DROPPED);
  });

  it("clears its own complaint when the engine comes back", async () => {
    const poll = await mountPoll();
    vi.mocked(api.getHealth).mockRejectedValueOnce(ENGINE_GONE);

    await act(async () => {
      await poll.current.checkStatus();
    });
    expect(useChatStore.getState().lastError).toMatch(/offline/i);

    await act(async () => {
      await poll.current.checkStatus();
    });

    expect(useChatStore.getState().connectionStatus).toBe("CONNECTED");
    expect(useChatStore.getState().lastError).toBeNull();
  });

  it("keeps an error the person has dismissed dismissed", async () => {
    const poll = await mountPoll();
    vi.mocked(api.getHealth).mockRejectedValueOnce(ENGINE_GONE);
    await act(async () => {
      await poll.current.checkStatus();
    });

    // The banner's dismiss button (App.tsx:107).
    act(() => {
      useChatStore.getState().setError(null);
    });
    await act(async () => {
      await poll.current.checkStatus();
    });

    expect(useChatStore.getState().lastError).toBeNull();
  });

  it("does not clear an error written while the poll was in flight either", async () => {
    const poll = await mountPoll();

    // The failure is written part-way through a poll that then succeeds: the poll must judge the
    // slot as it finds it at the end, not as it was when it started.
    let release: () => void = () => undefined;
    vi.mocked(api.getHealth).mockReturnValueOnce(
      new Promise((resolve) => {
        release = () => resolve(HEALTHY);
      })
    );

    let inFlight: Promise<void> = Promise.resolve();
    await act(async () => {
      inFlight = poll.current.checkStatus();
    });
    act(() => {
      useChatStore.getState().setError(PROVIDER_GAVE_NOTHING);
    });
    release();
    await act(async () => {
      await inFlight;
    });

    expect(useChatStore.getState().lastError).toBe(PROVIDER_GAVE_NOTHING);
  });
});