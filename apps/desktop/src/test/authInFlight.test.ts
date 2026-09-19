import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";

const tauri = vi.hoisted(() => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ invoke: tauri.invoke }));

import { initSessionAuth } from "../services/auth";
import { api } from "../services/api";
import { wsService } from "../services/websocket";

type TauriWindow = { __TAURI_INTERNALS__?: unknown };

/**
 * In the desktop app the token comes from the Rust side, which can be slow to answer while the engine
 * starts. Everything that needs it on launch (the status poll, the WebSocket) asks at once, and each
 * used to queue its own request behind the slow one.
 */
describe("initSessionAuth in the desktop app", () => {
  beforeEach(() => {
    api.setSessionToken(null);
    wsService.setSessionToken(null);
    tauri.invoke.mockReset();
    (window as unknown as TauriWindow).__TAURI_INTERNALS__ = {};
  });

  afterEach(() => {
    delete (window as unknown as TauriWindow).__TAURI_INTERNALS__;
  });

  it("shares one request between callers that ask at the same time", async () => {
    tauri.invoke.mockImplementation(() => new Promise((resolve) => setTimeout(() => resolve("tok-1"), 20)));

    const tokens = await Promise.all([initSessionAuth(), initSessionAuth(), initSessionAuth()]);

    expect(tokens).toEqual(["tok-1", "tok-1", "tok-1"]);
    expect(tauri.invoke).toHaveBeenCalledTimes(1);
    expect(api.getSessionToken()).toBe("tok-1");
    expect(wsService.getSessionToken()).toBe("tok-1");
  });

  it("asks again after a failed attempt instead of remembering the failure", async () => {
    tauri.invoke.mockRejectedValueOnce(new Error("engine not ready")).mockResolvedValueOnce("tok-2");
    vi.spyOn(console, "debug").mockImplementation(() => {});

    const first = await initSessionAuth();
    const second = await initSessionAuth();

    expect(first).toBeNull();
    expect(second).toBe("tok-2");
    expect(tauri.invoke).toHaveBeenCalledTimes(2);
  });

  it("does not ask again once it has a token", async () => {
    tauri.invoke.mockResolvedValue("tok-3");

    await initSessionAuth();
    await initSessionAuth();

    expect(tauri.invoke).toHaveBeenCalledTimes(1);
  });
});
