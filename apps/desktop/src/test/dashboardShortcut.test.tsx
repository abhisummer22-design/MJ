import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";
import { App } from "../App";
import { useChatStore } from "../state/chatStore";

/**
 * The dashboard has two independent triggers: the header button and Ctrl/Cmd+Shift+D.
 * The shortcut exists because a report came in of the button appearing to do nothing in
 * the Tauri webview while working everywhere it could be reproduced - two paths make that
 * distinguishable, and a shortcut for a status screen is worth having either way.
 */

vi.mock("../hooks/useWebSocket", () => ({
  useWebSocket: () => ({ sendStreamingMessage: vi.fn(), interrupt: vi.fn(), isStreaming: false, isLoading: false }),
}));

vi.mock("../hooks/useBackendStatus", () => ({
  useBackendStatus: () => ({
    connectionStatus: "CONNECTED",
    backendInfo: null,
    lastError: null,
    checkStatus: vi.fn(),
  }),
}));

vi.mock("../hooks/useWakeWord", () => ({ useWakeWord: () => ({ listening: false }) }));

describe("dashboard triggers", () => {
  beforeEach(() => {
    act(() => {
      useChatStore.setState({ messages: [], pendingConfirmations: [], lastError: null, isStreaming: false });
    });
  });

  it("opens from the header button", () => {
    render(<App />);
    expect(document.querySelector(".dashboard-overlay")).toBeNull();

    fireEvent.click(screen.getByLabelText("Open activity dashboard"));

    expect(document.querySelector(".dashboard-overlay")).not.toBeNull();
  });

  it("opens from Ctrl+Shift+D without touching the button", () => {
    render(<App />);

    fireEvent.keyDown(window, { key: "D", ctrlKey: true, shiftKey: true });

    expect(document.querySelector(".dashboard-overlay")).not.toBeNull();
  });

  it("closes again on a second press, so the same keys toggle it", () => {
    render(<App />);
    fireEvent.keyDown(window, { key: "d", ctrlKey: true, shiftKey: true });
    expect(document.querySelector(".dashboard-overlay")).not.toBeNull();

    fireEvent.keyDown(window, { key: "d", ctrlKey: true, shiftKey: true });

    expect(document.querySelector(".dashboard-overlay")).toBeNull();
  });

  it("ignores the key without both modifiers", () => {
    /* Plain "d" is a character someone is typing into the chat box, and Ctrl+D alone is
       taken by the browser; neither should throw a panel over what they are doing. */
    render(<App />);

    fireEvent.keyDown(window, { key: "d" });
    fireEvent.keyDown(window, { key: "d", ctrlKey: true });

    expect(document.querySelector(".dashboard-overlay")).toBeNull();
  });
});
