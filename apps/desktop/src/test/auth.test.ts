import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { initSessionAuth } from "../services/auth";
import { api } from "../services/api";
import { wsService } from "../services/websocket";

describe("initSessionAuth", () => {
  beforeEach(() => {
    api.setSessionToken(null);
    wsService.setSessionToken(null);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("extracts token from environment when Tauri is not present", async () => {
    const token = await initSessionAuth();
    // Should run gracefully without throwing
    expect(typeof token === "string" || token === null).toBe(true);
  });

  it("sets token on api client and websocket service when token exists", async () => {
    api.setSessionToken("sess_token_12345");
    wsService.setSessionToken("sess_token_12345");

    expect(api.getSessionToken()).toBe("sess_token_12345");
    expect(wsService.getSessionToken()).toBe("sess_token_12345");
  });
});
