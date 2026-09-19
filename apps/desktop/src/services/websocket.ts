/**
 * Centralized WebSocket Streaming Client for MJ Engine.
 */

import type {
  WSServerMessage,
  WSUserInputMessage,
  WSInterruptMessage,
  ConnectionStatus,
} from "../types/api";

const DEFAULT_HTTP_URL = "http://127.0.0.1:8765";

/**
 * The longest the client waits between attempts to reconnect. It never stops trying: it used to give
 * up after five attempts, so an engine that took longer than that to start (or a session token that
 * arrived after them) left the chat dead until the app was restarted.
 */
const MAX_RECONNECT_DELAY_MS = 5000;

/** What the user sees when a message cannot be sent because the engine connection is not up. */
export const NOT_CONNECTED_MESSAGE =
  "Not connected to the MJ engine yet. It is reconnecting, so try again in a moment.";

export function getWebSocketUrl(httpBaseUrl?: string, token?: string | null, path: string = "/ws"): string {
  const base = (httpBaseUrl || import.meta.env.VITE_MJ_API_BASE_URL || DEFAULT_HTTP_URL).replace(/\/+$/, "");
  const wsBase = base.replace(/^http:\/\//i, "ws://").replace(/^https:\/\//i, "wss://");
  const wsUrl = `${wsBase}${path}`;
  const activeToken = token !== undefined ? token : import.meta.env.VITE_MJ_SESSION_TOKEN || null;
  return activeToken ? `${wsUrl}?token=${encodeURIComponent(activeToken)}` : wsUrl;
}

export type WebSocketMessageHandler = (message: WSServerMessage) => void;
export type WebSocketStatusHandler = (status: ConnectionStatus) => void;

export class WebSocketClient {
  private ws: WebSocket | null = null;
  private url: string;
  private sessionToken: string | null = null;
  private messageHandlers: Set<WebSocketMessageHandler> = new Set();
  private statusHandlers: Set<WebSocketStatusHandler> = new Set();
  private reconnectAttempts = 0;
  private reconnectTimeout: number | null = null;
  private intentionallyClosed = false;
  /** Set by connect(), cleared by disconnect(): whether the app wants a live connection at all. */
  private wantsConnection = false;
  private status: ConnectionStatus = "DISCONNECTED";

  constructor(url?: string, sessionToken?: string | null) {
    this.sessionToken = sessionToken !== undefined ? sessionToken : import.meta.env.VITE_MJ_SESSION_TOKEN || null;
    this.url = url || getWebSocketUrl(undefined, this.sessionToken);
  }

  public setSessionToken(token: string | null): void {
    const changed = token !== this.sessionToken;
    this.sessionToken = token;
    this.url = getWebSocketUrl(undefined, token);

    // Every attempt made before the token was known was made with the wrong one. Try again now with
    // the right one instead of waiting out the backoff.
    if (changed && this.wantsConnection && !this.isOpenOrConnecting()) {
      this.reconnect();
    }
  }

  public getSessionToken(): string | null {
    return this.sessionToken;
  }

  public getStatus(): ConnectionStatus {
    return this.status;
  }

  public onMessage(handler: WebSocketMessageHandler): () => void {
    this.messageHandlers.add(handler);
    return () => this.messageHandlers.delete(handler);
  }

  public onStatusChange(handler: WebSocketStatusHandler): () => void {
    this.statusHandlers.add(handler);
    handler(this.status);
    return () => this.statusHandlers.delete(handler);
  }

  private setStatus(newStatus: ConnectionStatus): void {
    if (this.status !== newStatus) {
      this.status = newStatus;
      this.statusHandlers.forEach((handler) => handler(newStatus));
    }
  }

  private isOpen(): boolean {
    return this.ws !== null && this.ws.readyState === WebSocket.OPEN;
  }

  private isOpenOrConnecting(): boolean {
    return this.ws !== null && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING);
  }

  public connect(): void {
    this.wantsConnection = true;
    if (this.isOpenOrConnecting()) {
      return;
    }

    this.intentionallyClosed = false;
    this.setStatus("CONNECTING");

    let socket: WebSocket;
    try {
      socket = new WebSocket(this.url);
    } catch {
      this.setStatus("ERROR");
      this.scheduleReconnect();
      return;
    }
    this.ws = socket;

    // Each handler first checks that it still speaks for the current socket. One that has been
    // replaced (reconnect(), or a new token) can still deliver a late close event, and that must not
    // start a second reconnect loop beside the live one.
    socket.onopen = () => {
      if (this.ws !== socket) return;
      this.reconnectAttempts = 0;
      this.setStatus("CONNECTED");
    };

    socket.onmessage = (event: MessageEvent) => {
      if (this.ws !== socket) return;
      try {
        const parsed = JSON.parse(event.data) as WSServerMessage;
        this.messageHandlers.forEach((handler) => handler(parsed));
      } catch {
        // Ignore malformed WS frames
      }
    };

    socket.onerror = () => {
      if (this.ws !== socket) return;
      this.setStatus("ERROR");
    };

    socket.onclose = () => {
      if (this.ws !== socket) return;
      this.setStatus("DISCONNECTED");
      if (!this.intentionallyClosed) {
        this.scheduleReconnect();
      }
    };
  }

  /** Drops any socket and connects again right now, with a fresh backoff. */
  public reconnect(): void {
    this.wantsConnection = true;
    this.clearReconnectTimer();
    this.reconnectAttempts = 0;
    this.dropSocket();
    this.connect();
  }

  /** Makes sure a connection is open or on its way, and leaves a healthy one alone. */
  public ensureConnected(): void {
    if (!this.isOpenOrConnecting()) {
      this.reconnect();
    }
  }

  /**
   * Resolves once the connection is open (starting one if there is none), or rejects after
   * `timeoutMs`. Sending straight after startup or a network blip would otherwise fail the message.
   */
  public whenOpen(timeoutMs: number = 4000): Promise<void> {
    if (this.isOpen()) {
      return Promise.resolve();
    }
    this.ensureConnected();

    return new Promise<void>((resolve, reject) => {
      let stopWatching: () => void = () => undefined;
      const timer = window.setTimeout(() => {
        stopWatching();
        reject(new Error(NOT_CONNECTED_MESSAGE));
      }, timeoutMs);

      stopWatching = this.onStatusChange((status) => {
        if (status === "CONNECTED") {
          window.clearTimeout(timer);
          stopWatching();
          resolve();
        }
      });
    });
  }

  private scheduleReconnect(): void {
    if (this.intentionallyClosed) {
      return;
    }

    this.reconnectAttempts += 1;
    const delay = Math.min(1000 * this.reconnectAttempts, MAX_RECONNECT_DELAY_MS);

    this.clearReconnectTimer();
    this.reconnectTimeout = window.setTimeout(() => {
      this.reconnectTimeout = null;
      this.connect();
    }, delay);
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimeout !== null) {
      clearTimeout(this.reconnectTimeout);
      this.reconnectTimeout = null;
    }
  }

  /** Closes the current socket and detaches it first, so nothing it does afterwards is heard. */
  private dropSocket(): void {
    const socket = this.ws;
    if (!socket) {
      return;
    }
    this.ws = null;
    socket.onopen = null;
    socket.onmessage = null;
    socket.onerror = null;
    socket.onclose = null;
    try {
      socket.close();
    } catch {
      // Already closed; nothing to do.
    }
  }

  public sendUserInput(text: string, requestId?: string, sessionId: string = "default-session"): string {
    const reqId = requestId || `req-${Date.now()}-${Math.random().toString(36).substring(2, 7)}`;

    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      throw new Error("WebSocket connection is not open. Connect before sending.");
    }

    const payload: WSUserInputMessage = {
      type: "USER_INPUT",
      request_id: reqId,
      session_id: sessionId,
      input_type: "text",
      text,
    };

    this.ws.send(JSON.stringify(payload));
    return reqId;
  }

  public sendInterrupt(requestId: string): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      const payload: WSInterruptMessage = {
        type: "INTERRUPT",
        request_id: requestId,
      };
      this.ws.send(JSON.stringify(payload));
    }
  }

  public disconnect(): void {
    this.intentionallyClosed = true;
    this.wantsConnection = false;
    this.clearReconnectTimer();
    this.dropSocket();
    this.setStatus("DISCONNECTED");
  }
}

export const wsService = new WebSocketClient();
