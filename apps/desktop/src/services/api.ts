/**
 * Centralized API Client for MJ Backend Engine.
 */

import type {
  BackendHealthResponse,
  BackendStatusResponse,
  ApiErrorResponse,
} from "../types/api";

const DEFAULT_BASE_URL = "http://127.0.0.1:8765";

export class ApiClient {
  private baseUrl: string;
  private timeoutMs: number;

  constructor(baseUrl?: string, timeoutMs: number = 5000) {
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
          // Response was not JSON, retain default error message
        }
        throw new Error(errorMessage);
      }

      return (await response.json()) as T;
    } catch (error) {
      clearTimeout(timeoutId);
      if (error instanceof DOMException && error.name === "AbortError") {
        throw new Error("Request timeout. The MJ backend did not respond in time.");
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
   * Fetch backend status and readiness metadata.
   */
  public async getStatus(): Promise<BackendStatusResponse> {
    return this.request<BackendStatusResponse>("/status");
  }

  /**
   * Send chat message.
   * Note: The Step 0.2 backend does not yet expose /chat.
   * This method gracefully handles the foundation state without simulating AI.
   */
  public async sendChatMessage(_content: string): Promise<string> {
    try {
      // Attempt chat endpoint if implemented in future phases
      const res = await this.request<{ response: string }>("/chat", {
        method: "POST",
        body: JSON.stringify({ message: _content }),
      });
      return res.response;
    } catch (err: unknown) {
      const errorMsg = err instanceof Error ? err.message : String(err);
      if (errorMsg.includes("404") || errorMsg.includes("Not Found")) {
        return "MJ backend is connected, but chat execution is not available yet (Phase 0 / Step 0.3 foundation baseline).";
      }
      throw err;
    }
  }
}

export const api = new ApiClient();
