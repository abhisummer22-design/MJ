import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, act, waitFor } from "@testing-library/react";
import { useChatStore } from "../state/chatStore";

const ws = vi.hoisted(() => ({
  connect: vi.fn(),
  ensureConnected: vi.fn(),
  whenOpen: vi.fn(),
  sendUserInput: vi.fn(),
  sendInterrupt: vi.fn(),
  onMessage: vi.fn(),
  onStatusChange: vi.fn(() => () => undefined),
}));
const auth = vi.hoisted(() => ({ initSessionAuth: vi.fn() }));

vi.mock("../services/websocket", () => ({ wsService: ws, NOT_CONNECTED_MESSAGE: "not connected" }));
vi.mock("../services/auth", () => auth);

import { useWebSocket } from "../hooks/useWebSocket";

describe("useWebSocket connection handling", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    auth.initSessionAuth.mockResolvedValue("tok");
    ws.onMessage.mockReturnValue(() => undefined);
    ws.whenOpen.mockResolvedValue(undefined);
    ws.sendUserInput.mockReturnValue("req-1");
    act(() => {
      useChatStore.setState({
        messages: [],
        isLoading: false,
        isStreaming: false,
        lastError: null,
        connectionStatus: "CONNECTING",
      });
    });
  });

  it("waits for the session token before it connects", async () => {
    let release: (token: string) => void = () => undefined;
    auth.initSessionAuth.mockReturnValue(new Promise<string>((resolve) => (release = resolve)));

    renderHook(() => useWebSocket());
    expect(ws.connect).not.toHaveBeenCalled();

    await act(async () => release("tok"));

    await waitFor(() => expect(ws.connect).toHaveBeenCalledTimes(1));
  });

  it("still connects when the token cannot be read", async () => {
    auth.initSessionAuth.mockRejectedValue(new Error("no desktop bridge"));

    renderHook(() => useWebSocket());

    await waitFor(() => expect(ws.connect).toHaveBeenCalledTimes(1));
  });

  it("does not connect if it is unmounted before the token arrives", async () => {
    let release: (token: string) => void = () => undefined;
    auth.initSessionAuth.mockReturnValue(new Promise<string>((resolve) => (release = resolve)));

    const { unmount } = renderHook(() => useWebSocket());
    unmount();
    await act(async () => release("tok"));

    expect(ws.connect).not.toHaveBeenCalled();
  });

  it("brings the socket back when the engine status turns CONNECTED", () => {
    renderHook(() => useWebSocket());
    expect(ws.ensureConnected).not.toHaveBeenCalled();

    act(() => useChatStore.setState({ connectionStatus: "CONNECTED" }));

    expect(ws.ensureConnected).toHaveBeenCalled();
  });

  it("sends a message once the socket is open", async () => {
    const { result } = renderHook(() => useWebSocket());

    act(() => result.current.sendStreamingMessage("open notepad"));

    await waitFor(() => expect(ws.sendUserInput).toHaveBeenCalledWith("open notepad"));
    expect(ws.whenOpen).toHaveBeenCalled();
    const { messages } = useChatStore.getState();
    expect(messages[messages.length - 1]).toMatchObject({ role: "user", content: "open notepad" });
  });

  it("reports a message that could not be sent, and stops showing it as loading", async () => {
    ws.whenOpen.mockRejectedValue(new Error("not connected"));
    const { result } = renderHook(() => useWebSocket());

    act(() => result.current.sendStreamingMessage("open notepad"));

    await waitFor(() => expect(useChatStore.getState().lastError).toBe("not connected"));
    expect(useChatStore.getState().isLoading).toBe(false);
    expect(ws.sendUserInput).not.toHaveBeenCalled();
  });

  it("ignores an empty message", () => {
    const { result } = renderHook(() => useWebSocket());

    act(() => result.current.sendStreamingMessage("   "));

    expect(ws.whenOpen).not.toHaveBeenCalled();
    expect(useChatStore.getState().messages).toHaveLength(0);
  });
});
