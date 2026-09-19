import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { NOT_CONNECTED_MESSAGE, WebSocketClient } from "../services/websocket";

/**
 * What used to go wrong: the socket was opened at launch without the session token, retried five
 * times over about fifteen seconds while the engine was still starting, and then never tried again -
 * so the chat stayed dead ("WebSocket connection is not open") until the app was restarted, even
 * though the engine was up and the status poll said so.
 */

/** A stand-in for the browser's WebSocket that either opens shortly after creation or is refused. */
class FakeSocket {
  static OPEN = 1;
  static CONNECTING = 0;
  static CLOSING = 2;
  static CLOSED = 3;

  static instances: FakeSocket[] = [];
  static times: number[] = [];
  /** How long until it opens. `null` means the engine is not there: it closes almost at once. */
  static opensAfterMs: number | null = 10;

  public readyState = FakeSocket.CONNECTING;
  public onopen: (() => void) | null = null;
  public onmessage: ((event: { data: string }) => void) | null = null;
  public onerror: (() => void) | null = null;
  public onclose: (() => void) | null = null;
  public sent: string[] = [];

  constructor(public url: string) {
    FakeSocket.instances.push(this);
    FakeSocket.times.push(Date.now());
    setTimeout(() => {
      if (this.readyState !== FakeSocket.CONNECTING) return; // closed by the client in the meantime
      if (FakeSocket.opensAfterMs === null) {
        this.readyState = FakeSocket.CLOSED;
        this.onerror?.();
        this.onclose?.();
      } else {
        this.readyState = FakeSocket.OPEN;
        this.onopen?.();
      }
    }, FakeSocket.opensAfterMs ?? 5);
  }

  send(data: string) {
    this.sent.push(data);
  }

  close() {
    this.readyState = FakeSocket.CLOSED;
    this.onclose?.();
  }
}

function newClient(): WebSocketClient {
  return new WebSocketClient("ws://127.0.0.1:8765/ws");
}

describe("WebSocketClient reconnecting", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("WebSocket", FakeSocket);
    FakeSocket.instances = [];
    FakeSocket.times = [];
    FakeSocket.opensAfterMs = 10;
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("keeps trying past the old five-attempt limit", async () => {
    FakeSocket.opensAfterMs = null;
    const client = newClient();

    client.connect();
    await vi.advanceTimersByTimeAsync(60_000);

    // 1s, 2s, 3s, 4s, 5s and then every 5s: about fifteen attempts in a minute, not six.
    expect(FakeSocket.instances.length).toBeGreaterThan(10);
    client.disconnect();
  });

  it("never waits more than five seconds between attempts", async () => {
    FakeSocket.opensAfterMs = null;
    const client = newClient();

    client.connect();
    await vi.advanceTimersByTimeAsync(120_000);

    const gaps = FakeSocket.times.slice(1).map((t, i) => t - FakeSocket.times[i]);
    expect(Math.max(...gaps)).toBeLessThanOrEqual(5100);
    client.disconnect();
  });

  it("connects at once when the token turns up after attempts have failed", async () => {
    FakeSocket.opensAfterMs = null;
    const client = newClient();
    client.connect();
    await vi.advanceTimersByTimeAsync(2500); // a couple of refused attempts, a longer wait now pending
    const before = FakeSocket.instances.length;

    client.setSessionToken("fresh-token");

    expect(FakeSocket.instances).toHaveLength(before + 1);
    expect(FakeSocket.instances[before].url).toContain("token=fresh-token");
    client.disconnect();
  });

  it("does not connect on its own when a token arrives before the app asked for a connection", () => {
    const client = newClient();

    client.setSessionToken("early-token");

    expect(FakeSocket.instances).toHaveLength(0);
  });

  it("leaves an open connection alone, even when the token changes or a caller just wants to be sure", async () => {
    const client = newClient();
    client.connect();
    await vi.advanceTimersByTimeAsync(20);
    expect(client.getStatus()).toBe("CONNECTED");

    client.setSessionToken("another-token");
    client.ensureConnected();

    expect(FakeSocket.instances).toHaveLength(1);
    client.disconnect();
  });

  it("starts a connection when there is none, and restarts one that has died", async () => {
    const client = newClient();

    client.ensureConnected();
    expect(FakeSocket.instances).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(20);

    FakeSocket.instances[0].readyState = FakeSocket.CLOSED; // it died and nothing told us
    client.ensureConnected();

    expect(FakeSocket.instances).toHaveLength(2);
    client.disconnect();
  });

  it("stops hearing from a socket it has replaced, so it cannot start a second reconnect loop", async () => {
    const client = newClient();
    client.connect();
    await vi.advanceTimersByTimeAsync(20);
    const old = FakeSocket.instances[0];

    client.reconnect();

    expect(FakeSocket.instances).toHaveLength(2);
    expect(old.readyState).toBe(FakeSocket.CLOSED);
    expect(old.onclose).toBeNull();
    client.disconnect();
  });

  it("stops retrying for good once it is disconnected on purpose, and can connect again afterwards", async () => {
    FakeSocket.opensAfterMs = null;
    const client = newClient();
    client.connect();
    await vi.advanceTimersByTimeAsync(500); // first attempt refused, a retry pending

    client.disconnect();
    const count = FakeSocket.instances.length;
    await vi.advanceTimersByTimeAsync(30_000);
    expect(FakeSocket.instances).toHaveLength(count);

    FakeSocket.opensAfterMs = 10;
    client.connect();
    await vi.advanceTimersByTimeAsync(20);
    expect(client.getStatus()).toBe("CONNECTED");
    client.disconnect();
  });
});

describe("WebSocketClient.whenOpen", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("WebSocket", FakeSocket);
    FakeSocket.instances = [];
    FakeSocket.times = [];
    FakeSocket.opensAfterMs = 10;
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("resolves at once when the connection is already open", async () => {
    const client = newClient();
    client.connect();
    await vi.advanceTimersByTimeAsync(20);

    await expect(client.whenOpen(1000)).resolves.toBeUndefined();
    expect(FakeSocket.instances).toHaveLength(1);
    client.disconnect();
  });

  it("starts a connection when there is none and resolves once it opens", async () => {
    const client = newClient();

    const opened = client.whenOpen(4000);
    await vi.advanceTimersByTimeAsync(20);

    await expect(opened).resolves.toBeUndefined();
    expect(FakeSocket.instances).toHaveLength(1);
    client.disconnect();
  });

  it("gives up after the timeout when the engine never answers", async () => {
    FakeSocket.opensAfterMs = null;
    const client = newClient();

    const opened = client.whenOpen(1000);
    const assertion = expect(opened).rejects.toThrow(NOT_CONNECTED_MESSAGE);
    await vi.advanceTimersByTimeAsync(1100);

    await assertion;
    client.disconnect();
  });
});
