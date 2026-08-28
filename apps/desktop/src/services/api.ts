/**
 * Centralized API Client for MJ Backend Engine.
 */

import type {
  BackendHealthResponse,
  BackendStatusResponse,
  ChatRequestPayload,
  ChatResponsePayload,
  SessionHistoryResponse,
  ChatMessage,
  MessageRole,
  ApiErrorResponse,
} from "../types/api";

const DEFAULT_BASE_URL = "http://127.0.0.1:8765";

export class ApiClient {
  private baseUrl: string;
  private timeoutMs: number;

  constructor(baseUrl?: string, timeoutMs: number = 35000) {
    this.baseUrl = (baseUrl || import.meta.env.VITE_MJ_API_BASE_URL || DEFAULT_BASE_URL).replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
  }

  public getBaseUrl(): string {
    return this.baseUrl;
  }

  private async request<T>(path: string, options: RequestInit = {}): Promise<T> {
    const url = `${this.baseUrl}${path.startsWith("/") ? path : `/${path}`}`;
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), this.timeoutMs);

    try {
      const response = await fetch(url, {
        ...options,
        signal: controller.signal,
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
          ...(options.headers || {}),
        },
      });

      clearTimeout(timeoutId);

      if (!response.ok) {
        let errorMessage = `HTTP error ${response.status} (${response.statusText})`;
        try {
          const errorBody = (await response.json()) as ApiErrorResponse;
          if (errorBody?.error?.message) {
            errorMessage = errorBody.error.message;
          }
        } catch {
          // Non-JSON error body fallback
        }
        throw new Error(errorMessage);
      }

      return (await response.json()) as T;
    } catch (error) {
      clearTimeout(timeoutId);
      if (error instanceof DOMException && error.name === "AbortError") {
        throw new Error("Request timeout. The MJ backend or AI model took too long to respond.");
      }
      if (error instanceof TypeError && error.message.includes("Failed to fetch")) {
        throw new Error("Backend offline. Make sure the MJ Engine is running on " + this.baseUrl);
      }
      throw error;
    }
  }

  /**
   * Fetch backend operational health.
   */
  public async getHealth(): Promise<BackendHealthResponse> {
    return this.request<BackendHealthResponse>("/health");
  }

  /**
   * Fetch backend status, environment, and AI reachability metadata.
   */
  public async getStatus(): Promise<BackendStatusResponse> {
    return this.request<BackendStatusResponse>("/status");
  }

  /**
   * Fetch historical messages for a session from persistent database.
   */
  public async getConversationHistory(sessionId: string = "default-session"): Promise<ChatMessage[]> {
    const res = await this.request<SessionHistoryResponse>(`/sessions/${encodeURIComponent(sessionId)}/messages`);
    return (res.messages || []).map((m) => ({
      id: m.id,
      role: (m.role as MessageRole) || "user",
      content: m.content,
      createdAt: new Date(m.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      isStreaming: false,
    }));
  }

  /**
   * Send non-streaming chat message to MJ Engine and receive response.
   */
  public async sendChatMessage(content: string, sessionId: string = "default-session"): Promise<string> {
    const payload: ChatRequestPayload = {
      session_id: sessionId,
      input_type: "text",
      text: content,
    };

    const res = await this.request<ChatResponsePayload>("/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    });

    if (!res.message || typeof res.message.content !== "string") {
      throw new Error("Invalid response format received from MJ chat service.");
    }

    return res.message.content;
  }
}

export const api = new ApiClient();
