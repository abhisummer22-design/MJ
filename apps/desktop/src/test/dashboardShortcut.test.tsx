import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, act } from "@testing-library/react";
import { App } from "../App";
import { useChatStore } from "../state/chatStore";

/**
 * The dashboard used to be a panel you could open and close over the chat, with a header
 * button and a Ctrl+Shift+D shortcut as two independent ways in. A user report that the
 * "cross to cancel" kept dropping them back into a bare chat screen (not what they wanted)
 * settled the two into one: the dashboard is now the only screen, the chat renders inside
 * it, and there is nothing left to open, close, or toggle.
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

const embed = () => document.querySelector(".dashboard-embed");

describe("the merged dashboard", () => {
  beforeEach(() => {
    act(() => {
      useChatStore.setState({ messages: [], pendingConfirmations: [], lastError: null, isStreaming: false });
    });
  });

  it("is on screen as soon as the app starts, with no button needed to reach it", () => {
    render(<App />);

    expect(embed()).not.toBeNull();
  });

  it("has no close control and no header button for it", () => {
    render(<App />);

    expect(screen.queryByLabelText("Close dashboard")).toBeNull();
    expect(screen.queryByLabelText("Open activity dashboard")).toBeNull();
  });

  it("does not toggle on Ctrl+Shift+D - there is nothing left to toggle", () => {
    render(<App />);

    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "d", ctrlKey: true, shiftKey: true }));
    });

    expect(embed()).not.toBeNull();
  });

  it("shows the chat input inside the same screen as the sphere", () => {
    render(<App />);

    expect(embed()?.querySelector(".sphere-container")).not.toBeNull();
    expect(screen.getByPlaceholderText(/type a message/i)).toBeInTheDocument();
  });
});
