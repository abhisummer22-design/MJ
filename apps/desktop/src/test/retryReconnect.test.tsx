import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

const ws = vi.hoisted(() => ({ ensureConnected: vi.fn() }));
const checkStatus = vi.hoisted(() => vi.fn());

vi.mock("../services/websocket", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../services/websocket")>()),
  wsService: ws,
}));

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
    connectionStatus: "CONNECTED",
    backendInfo: null,
    lastError: "WebSocket connection is not open. Connect before sending.",
    checkStatus,
  }),
}));

vi.mock("../hooks/useWakeWord", () => ({
  useWakeWord: () => ({ listening: false }),
}));

import { App } from "../App";

/**
 * "Retry" used to refresh only the REST status. The status came back fine ("Engine Online") while
 * the WebSocket the chat actually talks over stayed dead, so Retry looked like it did nothing.
 */
describe("Retry after the connection has failed", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("brings the WebSocket back as well as re-checking the engine", () => {
    render(<App />);

    fireEvent.click(screen.getByRole("button", { name: /retry/i }));

    expect(ws.ensureConnected).toHaveBeenCalledTimes(1);
    expect(checkStatus).toHaveBeenCalledTimes(1);
  });

  it("does the same from the header's refresh button", () => {
    render(<App />);

    fireEvent.click(screen.getByLabelText("Refresh connection"));

    expect(ws.ensureConnected).toHaveBeenCalledTimes(1);
    expect(checkStatus).toHaveBeenCalledTimes(1);
  });
});
