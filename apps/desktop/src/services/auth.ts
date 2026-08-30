/**
 * Desktop Authentication and Session Token Service.
 * Retrieves ephemeral session token from Tauri sidecar or dev environment.
 */

import { api } from "./api";
import { wsService } from "./websocket";

let isInitialized = false;

export async function initSessionAuth(): Promise<string | null> {
  if (isInitialized && api.getSessionToken()) {
    return api.getSessionToken();
  }

  let token: string | null = null;

  // 1. Try Tauri invoke if in Tauri environment
  try {
    const isTauri =
      typeof window !== "undefined" &&
      Boolean((window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__);
    if (isTauri) {
      const { invoke } = await import("@tauri-apps/api/core");
      token = await invoke<string>("get_session_token");
    }
  } catch (err) {
    console.debug("Tauri get_session_token invoke skipped/failed:", err);
  }

  // 2. Fallback to Vite environment variable
  if (!token && typeof import.meta !== "undefined" && import.meta.env) {
    token = import.meta.env.VITE_MJ_SESSION_TOKEN || null;
  }

  if (token) {
    api.setSessionToken(token);
    wsService.setSessionToken(token);
  }

  isInitialized = true;
  return token;
}
