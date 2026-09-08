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
  ConfirmationItem,
  AIKeysStatusResponse,
  UpdateAIKeysPayload,
  SessionLogResponse,
  PreferencesResponse,
  UpdatePreferencesPayload,
  SuggestionsResponse,
  MemoryListResponse,
  GmailCredentialsStatus,
  UpdateGmailCredentialsPayload,
  GmailConnectionStatus,
  GmailConnectResponse,
  GmailDisconnectResponse,
} from "../types/api";

const DEFAULT_BASE_URL = "http://127.0.0.1:8765";

/** Matches CALLBACK_TIMEOUT_SECONDS in mj/gmail/oauth.py, plus a little slack. */
const GMAIL_CONNECT_TIMEOUT_MS = 310_000;

export class ApiClient {
  private baseUrl: string;
  private timeoutMs: number;
  private sessionToken: string | null = null;

  constructor(baseUrl?: string, timeoutMs: number = 35000) {
    this.baseUrl = (baseUrl || import.meta.env.VITE_MJ_API_BASE_URL || DEFAULT_BASE_URL).replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
    this.sessionToken = import.meta.env.VITE_MJ_SESSION_TOKEN || null;
  }

  public getBaseUrl(): string {
    return this.baseUrl;
  }

  public setSessionToken(token: string | null): void {
    this.sessionToken = token;
  }

  public getSessionToken(): string | null {
    return this.sessionToken;
  }

  private async request<T>(path: string, options: RequestInit = {}, timeoutMsOverride?: number): Promise<T> {
    const url = `${this.baseUrl}${path.startsWith("/") ? path : `/${path}`}`;
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), timeoutMsOverride ?? this.timeoutMs);

    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      Accept: "application/json",
      ...((options.headers as Record<string, string>) || {}),
    };

    if (this.sessionToken) {
      headers["X-MJ-Token"] = this.sessionToken;
    }

    try {
      const response = await fetch(url, {
        ...options,
        signal: controller.signal,
        headers,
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

  /**
   * Fetch all pending action confirmation requests.
   */
  public async getPendingConfirmations(): Promise<ConfirmationItem[]> {
    const res = await this.request<{ confirmations: ConfirmationItem[] }>("/confirmations/pending");
    return res.confirmations || [];
  }

  /**
   * Fetch a specific confirmation by ID.
   */
  public async getConfirmation(confirmationId: string): Promise<ConfirmationItem> {
    return this.request<ConfirmationItem>(`/confirmations/${encodeURIComponent(confirmationId)}`);
  }

  /**
   * Approve a pending confirmation request to resume execution.
   */
  public async approveConfirmation(confirmationId: string, resolvedBy: string = "user"): Promise<ConfirmationItem> {
    return this.request<ConfirmationItem>(`/confirmations/${encodeURIComponent(confirmationId)}/approve`, {
      method: "POST",
      body: JSON.stringify({ resolved_by: resolvedBy }),
    });
  }

  /**
   * Reject a pending confirmation request to block execution.
   */
  public async rejectConfirmation(confirmationId: string, resolvedBy: string = "user"): Promise<ConfirmationItem> {
    return this.request<ConfirmationItem>(`/confirmations/${encodeURIComponent(confirmationId)}/reject`, {
      method: "POST",
      body: JSON.stringify({ resolved_by: resolvedBy }),
    });
  }

  /**
   * Fetch which AI providers have an API key configured (masked, never the raw key).
   */
  public async getAIKeysStatus(): Promise<AIKeysStatusResponse> {
    return this.request<AIKeysStatusResponse>("/settings/ai-keys");
  }

  /**
   * Update one or more AI provider API keys. Applied live, no restart needed.
   */
  public async updateAIKeys(payload: UpdateAIKeysPayload): Promise<AIKeysStatusResponse> {
    return this.request<AIKeysStatusResponse>("/settings/ai-keys", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  }

  /**
   * Fetch whether Gmail's OAuth client credentials are stored (masked, never raw).
   */
  public async getGmailCredentialsStatus(): Promise<GmailCredentialsStatus> {
    return this.request<GmailCredentialsStatus>("/settings/gmail");
  }

  /**
   * Store the Google OAuth client ID and secret used to connect a Gmail account.
   */
  public async updateGmailCredentials(
    payload: UpdateGmailCredentialsPayload,
  ): Promise<GmailCredentialsStatus> {
    return this.request<GmailCredentialsStatus>("/settings/gmail", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  }

  /**
   * Whether a Gmail account is connected, and which one.
   */
  public async getGmailStatus(): Promise<GmailConnectionStatus> {
    return this.request<GmailConnectionStatus>("/gmail/status");
  }

  /**
   * Start the Google consent flow and wait for the user to finish it.
   *
   * Needs its own timeout: this request stays open while the user picks an account and
   * reads the consent screen, which routinely takes longer than the client's normal 35s.
   * The value matches the engine's own callback timeout, so the browser gives up at the
   * same moment the server stops waiting rather than before it.
   */
  public async connectGmail(): Promise<GmailConnectResponse> {
    return this.request<GmailConnectResponse>(
      "/gmail/connect",
      { method: "POST" },
      GMAIL_CONNECT_TIMEOUT_MS,
    );
  }

  /**
   * Delete MJ's stored authorization for the connected account.
   */
  public async disconnectGmail(): Promise<GmailDisconnectResponse> {
    return this.request<GmailDisconnectResponse>("/gmail/disconnect", { method: "POST" });
  }

  /**
   * List what MJ remembers.
   */
  public async getMemories(status: string = "ACTIVE"): Promise<MemoryListResponse> {
    return this.request<MemoryListResponse>(`/memories?status=${encodeURIComponent(status)}`);
  }

  /**
   * Forget one memory. Soft by default; `permanent` deletes the record outright.
   */
  public async forgetMemory(memoryId: string, permanent = false): Promise<{ memory_id: string }> {
    return this.request(`/memories/${encodeURIComponent(memoryId)}?permanent=${permanent}`, {
      method: "DELETE",
    });
  }

  /**
   * Fetch what MJ noticed. Returns nothing unless proactive assistance is enabled.
   */
  public async getSuggestions(): Promise<SuggestionsResponse> {
    return this.request<SuggestionsResponse>("/proactive/suggestions");
  }

  /**
   * Resume a paused or interrupted task from where it stopped.
   */
  public async resumeTask(taskId: string): Promise<{ task_id: string; status: string; summary: string }> {
    return this.request(`/tasks/${encodeURIComponent(taskId)}/resume`, { method: "POST" });
  }

  /**
   * Fetch current user preferences and the values each one accepts.
   */
  public async getPreferences(): Promise<PreferencesResponse> {
    return this.request<PreferencesResponse>("/preferences");
  }

  /**
   * Update one or more preferences. Applied live, no restart needed.
   */
  public async updatePreferences(payload: UpdatePreferencesPayload): Promise<PreferencesResponse> {
    return this.request<PreferencesResponse>("/preferences", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  }

  /**
   * Fetch the tail of the engine session log, optionally filtered by substring.
   */
  public async getSessionLogs(lines: number = 300, contains?: string): Promise<SessionLogResponse> {
    const params = new URLSearchParams({ lines: String(lines) });
    if (contains && contains.trim()) {
      params.set("contains", contains.trim());
    }
    return this.request<SessionLogResponse>(`/logs/session?${params.toString()}`);
  }
}

export const api = new ApiClient();
