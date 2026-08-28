/**
 * WebSocket streaming service placeholder for future MJ phases.
 */

export interface WebSocketStreamOptions {
  onMessage?: (chunk: string) => void;
  onError?: (error: Event | Error) => void;
  onClose?: () => void;
  onOpen?: () => void;
}

export class WebSocketClient {
  private socket: WebSocket | null = null;
  private wsUrl: string;

  constructor(wsUrl?: string) {
    const defaultHttp = import.meta.env.VITE_MJ_API_BASE_URL || "http://127.0.0.1:8765";
    const defaultWs = defaultHttp.replace(/^http/, "ws");
    this.wsUrl = wsUrl || `${defaultWs}/ws`;
  }

  public getWsUrl(): string {
    return this.wsUrl;
  }

  public connect(_options: WebSocketStreamOptions = {}): void {
    // Interface placeholder: WebSocket streaming endpoint will be implemented in future phase
  }

  public disconnect(): void {
    if (this.socket) {
      this.socket.close();
      this.socket = null;
    }
  }

  public isConnected(): boolean {
    return this.socket !== null && this.socket.readyState === WebSocket.OPEN;
  }
}

export const wsClient = new WebSocketClient();
