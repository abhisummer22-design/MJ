import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { ApiClient, ApiError, isNoLongerWaiting } from "../services/api";

describe("ApiClient", () => {
  let client: ApiClient;

  beforeEach(() => {
    client = new ApiClient("http://127.0.0.1:8765", 1000);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("fetches health successfully", async () => {
    const mockHealth = { status: "ok", service: "mj-engine" };
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: true,
      json: async () => mockHealth,
    } as Response);

    const result = await client.getHealth();
    expect(result).toEqual(mockHealth);
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "http://127.0.0.1:8765/health",
      expect.objectContaining({
        headers: expect.objectContaining({ "Content-Type": "application/json" }),
      })
    );
  });

  it("throws error when health check fails with non-200 status", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: false,
      status: 503,
      statusText: "Service Unavailable",
      json: async () => ({ error: { code: "UNAVAILABLE", message: "Engine starting" } }),
    } as Response);

    await expect(client.getHealth()).rejects.toThrow("Engine starting");
  });

  it("fetches status successfully", async () => {
    const mockStatus = {
      service: "mj-engine",
      environment: "development",
      status: "ready",
      ai_configured: true,
      ai_reachable: true,
    };
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: true,
      json: async () => mockStatus,
    } as Response);

    const result = await client.getStatus();
    expect(result).toEqual(mockStatus);
  });

  it("fetches conversation history successfully", async () => {
    const mockHistory = {
      session_id: "default-session",
      conversation_id: "conv-1",
      messages: [
        {
          id: "m-1",
          role: "user",
          content: "Hello MJ",
          created_at: "2026-08-28T07:00:00Z",
        },
        {
          id: "m-2",
          role: "assistant",
          content: "Hello human",
          created_at: "2026-08-28T07:00:01Z",
        },
      ],
    };

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: true,
      json: async () => mockHistory,
    } as Response);

    const history = await client.getConversationHistory("default-session");
    expect(history).toHaveLength(2);
    expect(history[0].role).toBe("user");
    expect(history[0].content).toBe("Hello MJ");
    expect(history[1].role).toBe("assistant");
    expect(history[1].content).toBe("Hello human");
  });

  it("sends chat message and parses real assistant response", async () => {
    const mockChatResponse = {
      message: {
        role: "assistant",
        content: "Hello from Qwen3 model via Tailscale!",
      },
      model: "qwen3:14b",
      finish_reason: "stop",
    };

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: true,
      json: async () => mockChatResponse,
    } as Response);

    const result = await client.sendChatMessage("Hello MJ");
    expect(result).toBe("Hello from Qwen3 model via Tailscale!");
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "http://127.0.0.1:8765/chat",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          session_id: "default-session",
          input_type: "text",
          text: "Hello MJ",
        }),
      })
    );
  });

  it("throws normalized error when /chat fails", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: false,
      status: 503,
      statusText: "Service Unavailable",
      json: async () => ({
        error: {
          code: "AI_ENDPOINT_UNREACHABLE",
          message: "AI endpoint is unreachable. Verify Tailscale.",
        },
      }),
    } as Response);

    await expect(client.sendChatMessage("Hello")).rejects.toThrow(
      "AI endpoint is unreachable. Verify Tailscale."
    );
  });

  it("injects X-MJ-Token header when session token is configured", async () => {
    client.setSessionToken("test-ephemeral-session-token");
    expect(client.getSessionToken()).toBe("test-ephemeral-session-token");

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: true,
      json: async () => ({ status: "ready" }),
    } as Response);

    await client.getStatus();

    expect(globalThis.fetch).toHaveBeenCalledWith(
      "http://127.0.0.1:8765/status",
      expect.objectContaining({
        headers: expect.objectContaining({
          "X-MJ-Token": "test-ephemeral-session-token",
        }),
      })
    );
  });

  describe("pending confirmations", () => {
    const waiting = {
      confirmation_id: "conf-1",
      task_id: "task-1",
      step_id: "step-1",
      tool_name: "system.delete_file",
      risk_level: "HIGH",
      title: "Delete report.txt",
      description: "Delete a file",
      target: "report.txt",
      status: "PENDING",
      created_at: "2026-09-20T10:00:00",
      expires_at: "2026-09-20T10:05:00",
    };

    it("reads the list the engine sends as it is", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({ ok: true, json: async () => [waiting] } as Response);

      await expect(client.getPendingConfirmations()).resolves.toEqual([waiting]);
      expect(globalThis.fetch).toHaveBeenCalledWith("http://127.0.0.1:8765/confirmations/pending", expect.anything());
    });

    it("reads an empty list as nothing waiting", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({ ok: true, json: async () => [] } as Response);

      await expect(client.getPendingConfirmations()).resolves.toEqual([]);
    });

    it("does not mistake an object around the list for the list", async () => {
      // The engine's reply is the list itself. The app used to read `{ confirmations }` from it, so every question
      // that was waiting looked absent, and nothing said so.
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
        ok: true,
        json: async () => ({ confirmations: [waiting] }),
      } as Response);

      await expect(client.getPendingConfirmations()).rejects.toThrow("Invalid response format");
    });
  });

  describe("a failed answer", () => {
    it("carries the HTTP status, so a question that is gone can be told from an outage", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
        ok: false,
        status: 400,
        statusText: "Bad Request",
        json: async () => ({
          error: { code: "INVALID_REQUEST", message: "Confirmation 'conf-1' has expired and cannot be approved." },
        }),
      } as Response);

      const failure = await client.approveConfirmation("conf-1").catch((error: unknown) => error);

      expect(failure).toBeInstanceOf(ApiError);
      expect(failure).toBeInstanceOf(Error);
      expect((failure as ApiError).status).toBe(400);
      expect((failure as ApiError).message).toBe("Confirmation 'conf-1' has expired and cannot be approved.");
      expect(isNoLongerWaiting(failure)).toBe(true);
    });

    it("counts only 400 and 404 as a question that can no longer be answered", () => {
      expect(isNoLongerWaiting(new ApiError("expired", 400))).toBe(true);
      expect(isNoLongerWaiting(new ApiError("not found", 404))).toBe(true);
      expect(isNoLongerWaiting(new ApiError("unauthorized", 401))).toBe(false);
      expect(isNoLongerWaiting(new ApiError("engine starting", 503))).toBe(false);
      expect(isNoLongerWaiting(new Error("Backend offline"))).toBe(false);
      expect(isNoLongerWaiting(null)).toBe(false);
      expect(isNoLongerWaiting(undefined)).toBe(false);
    });
  });
});
