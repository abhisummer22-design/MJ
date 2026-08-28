import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { WebSocketClient, getWebSocketUrl } from "../services/websocket";
import type { WSServerMessage } from "../types/api";

// Mock global WebSocket
class MockWebSocket {
  static OPEN = 1;
  static CONNECTING = 0;
  static CLOSING = 2;
  static CLOSED = 3;

  public readyState = MockWebSocket.CONNECTING;
  public url: string;
  public onopen: (() => void) | null = null;
  public onmessage: ((event: { data: string }) => void) | null = null;
  public onerror: (() => void) | null = null;
  public onclose: (() => void) | null = null;
  public sentData: string[] = [];

  constructor(url: string) {
    this.url = url;
    setTimeout(() => {
      this.readyState = MockWebSocket.OPEN;
      if (this.onopen) this.onopen();
    }, 10);
  }

  send(data: string) {
    this.sentData.push(data);
  }

  close() {
    this.readyState = MockWebSocket.CLOSED;
    if (this.onclose) this.onclose();
  }
}

describe("WebSocketClient Service", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("computes correct WebSocket URL from HTTP URL", () => {
    expect(getWebSocketUrl("http://127.0.0.1:8765")).toBe("ws://127.0.0.1:8765/ws");
    expect(getWebSocketUrl("https://ai.example.com")).toBe("wss://ai.example.com/ws");
  });

  it("connects and updates connection status to CONNECTED", async () => {
    const client = new WebSocketClient("ws://127.0.0.1:8765/ws");
    const statuses: string[] = [];
    client.onStatusChange((s) => statuses.push(s));

    client.connect();

    await new Promise((r) => setTimeout(r, 25));

    expect(client.getStatus()).toBe("CONNECTED");
    expect(statuses).toContain("CONNECTING");
    expect(statuses).toContain("CONNECTED");

    client.disconnect();
  });

  it("dispatches server messages to registered listeners", async () => {
    const client = new WebSocketClient("ws://127.0.0.1:8765/ws");
    const received: WSServerMessage[] = [];
    client.onMessage((msg) => received.push(msg));

    client.connect();
    await new Promise((r) => setTimeout(r, 25));

    const mockWs = (client as unknown as { ws: MockWebSocket }).ws;

    // Simulate RESPONSE_START
    mockWs.onmessage?.({ data: JSON.stringify({ type: "RESPONSE_START", request_id: "req-1" }) });

    // Simulate TEXT_DELTA
    mockWs.onmessage?.({ data: JSON.stringify({ type: "TEXT_DELTA", request_id: "req-1", content: "Hello" }) });

    // Simulate RESPONSE_COMPLETE
    mockWs.onmessage?.({ data: JSON.stringify({ type: "RESPONSE_COMPLETE", request_id: "req-1" }) });

    expect(received).toHaveLength(3);
    expect(received[0].type).toBe("RESPONSE_START");
    expect(received[1].type).toBe("TEXT_DELTA");
    expect((received[1] as { content: string }).content).toBe("Hello");
    expect(received[2].type).toBe("RESPONSE_COMPLETE");

    client.disconnect();
  });

  it("sends USER_INPUT JSON string when open", async () => {
    const client = new WebSocketClient("ws://127.0.0.1:8765/ws");
    client.connect();
    await new Promise((r) => setTimeout(r, 25));

    const reqId = client.sendUserInput("Hello MJ", "req-custom-123");
    expect(reqId).toBe("req-custom-123");

    const mockWs = (client as unknown as { ws: MockWebSocket }).ws;
    expect(mockWs.sentData).toHaveLength(1);
    const parsed = JSON.parse(mockWs.sentData[0]);
    expect(parsed.type).toBe("USER_INPUT");
    expect(parsed.request_id).toBe("req-custom-123");
    expect(parsed.text).toBe("Hello MJ");

    client.disconnect();
  });

  it("handles disconnect and updates status to DISCONNECTED", async () => {
    const client = new WebSocketClient("ws://127.0.0.1:8765/ws");
    client.connect();
    await new Promise((r) => setTimeout(r, 25));
    expect(client.getStatus()).toBe("CONNECTED");

    client.disconnect();
    expect(client.getStatus()).toBe("DISCONNECTED");
  });
});
