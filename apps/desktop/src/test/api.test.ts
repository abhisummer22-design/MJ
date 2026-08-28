import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { ApiClient } from "../services/api";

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
      ai_configured: false,
    };
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: true,
      json: async () => mockStatus,
    } as Response);

    const result = await client.getStatus();
    expect(result).toEqual(mockStatus);
  });

  it("throws error when status fetch fails", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(new TypeError("Failed to fetch"));

    await expect(client.getStatus()).rejects.toThrow(
      "Backend offline. Make sure the MJ Engine is running on http://127.0.0.1:8765"
    );
  });

  it("returns truthful foundation message when /chat endpoint returns 404", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: false,
      status: 404,
      statusText: "Not Found",
      json: async () => ({ error: { code: "NOT_FOUND", message: "Not Found" } }),
    } as Response);

    const response = await client.sendChatMessage("Hello MJ");
    expect(response).toContain("MJ backend is connected, but chat execution is not available yet");
  });
});
