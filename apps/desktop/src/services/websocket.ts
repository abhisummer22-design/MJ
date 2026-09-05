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
  private maxReconnectAttempts = 5;
  private reconnectTimeout: number | null = null;
  private intentionallyClosed = false;
  private status: ConnectionStatus = "DISCONNECTED";

  constructor(url?: string, sessionToken?: string | null) {
    this.sessionToken = sessionToken !== undefined ? sessionToken : import.meta.env.VITE_MJ_SESSION_TOKEN || null;
    this.url = url || getWebSocketUrl(undefined, this.sessionToken);
  }

  public setSessionToken(token: string | null): void {
    this.sessionToken = token;
    this.url = getWebSocketUrl(undefined, token);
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

  public connect(): void {
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }

    this.intentionallyClosed = false;
    this.setStatus("CONNECTING");

    try {
      this.ws = new WebSocket(this.url);

      this.ws.onopen = () => {
        this.reconnectAttempts = 0;
        this.setStatus("CONNECTED");
      };

      this.ws.onmessage = (event: MessageEvent) => {
        try {
          const parsed = JSON.parse(event.data) as WSServerMessage;
          this.messageHandlers.forEach((handler) => handler(parsed));
        } catch {
          // Ignore malformed WS frames
        }
      };

      this.ws.onerror = () => {
        this.setStatus("ERROR");
      };

      this.ws.onclose = () => {
        this.setStatus("DISCONNECTED");
        if (!this.intentionallyClosed) {
          this.scheduleReconnect();
        }
      };
    } catch {
      this.setStatus("ERROR");
      this.scheduleReconnect();
    }
  }

  private scheduleReconnect(): void {
    if (this.reconnectAttempts >= this.maxReconnectAttempts || this.intentionallyClosed) {
      return;
    }

    this.reconnectAttempts += 1;
    const delay = Math.min(1000 * this.reconnectAttempts, 5000);

    if (this.reconnectTimeout !== null) {
      clearTimeout(this.reconnectTimeout);
    }

    this.reconnectTimeout = window.setTimeout(() => {
      this.connect();
    }, delay);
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
    if (this.reconnectTimeout !== null) {
      clearTimeout(this.reconnectTimeout);
      this.reconnectTimeout = null;
    }
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
    this.setStatus("DISCONNECTED");
  }
}

export const wsService = new WebSocketClient();
