import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";
import { App } from "../App";
import { useChatStore } from "../state/chatStore";

/**
 * The dashboard is what MJ opens on, and it has two ways in and out: the header button
 * and Ctrl/Cmd+Shift+D.
 *
 * The shortcut exists because of a report where the button appeared to do nothing in the
 * Tauri webview while working everywhere it could be reproduced. It turned out the panel
 * was fine - the shortcut opened it - which is exactly the kind of answer two independent
 * triggers are for.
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

const overlay = () => document.querySelector(".dashboard-overlay");

describe("dashboard triggers", () => {
  beforeEach(() => {
    act(() => {
      useChatStore.setState({ messages: [], pendingConfirmations: [], lastError: null, isStreaming: false });
    });
  });

  it("is open when the app starts", () => {
    /* The whole point of the screen is to say what MJ is doing; behind a button nobody
       pressed, it may as well not exist. */
    render(<App />);

    expect(overlay()).not.toBeNull();
  });

  it("closes from its own close button, revealing the chat underneath", () => {
    render(<App />);

    fireEvent.click(screen.getByLabelText("Close dashboard"));

    expect(overlay()).toBeNull();
    expect(screen.getByPlaceholderText(/type a message/i)).toBeInTheDocument();
  });

  it("reopens from the header button after being closed", () => {
    render(<App />);
    fireEvent.click(screen.getByLabelText("Close dashboard"));
    expect(overlay()).toBeNull();

    fireEvent.click(screen.getByLabelText("Open activity dashboard"));

    expect(overlay()).not.toBeNull();
  });

  it("toggles with Ctrl+Shift+D, without touching the button", () => {
    render(<App />);

    fireEvent.keyDown(window, { key: "D", ctrlKey: true, shiftKey: true });
    expect(overlay()).toBeNull();

    fireEvent.keyDown(window, { key: "d", ctrlKey: true, shiftKey: true });
    expect(overlay()).not.toBeNull();
  });

  it("ignores the key without both modifiers", () => {
    /* Plain "d" is a character someone is typing into the chat box, and Ctrl+D alone is
       taken by the browser; neither should toggle a panel over what they are doing. */
    render(<App />);
    fireEvent.click(screen.getByLabelText("Close dashboard"));

    fireEvent.keyDown(window, { key: "d" });
    fireEvent.keyDown(window, { key: "d", ctrlKey: true });

    expect(overlay()).toBeNull();
  });

  it("keeps the dashboard button distinguishable from the refresh button next to it", () => {
    /* Both sat in the same row as small circular glyphs ("◎" beside "↻"), which is a real
       way to click the wrong one and conclude the dashboard is broken. */
    render(<App />);

    const dashboard = screen.getByLabelText("Open activity dashboard");
    const refresh = screen.getByLabelText("Refresh connection");

    expect(dashboard.textContent).not.toBe(refresh.textContent);
  });
});
