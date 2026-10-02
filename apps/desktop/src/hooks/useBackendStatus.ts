/**
 * Hook to manage and monitor backend engine health & status.
 */

import { useEffect, useCallback, useRef } from "react";
import { api } from "../services/api";
import { initSessionAuth } from "../services/auth";
import { useChatStore } from "../state/chatStore";
import { getErrorMessage } from "../utils/errors";

export function useBackendStatus(pollIntervalMs: number = 5000) {
  const connectionStatus = useChatStore((s) => s.connectionStatus);
  const backendInfo = useChatStore((s) => s.backendInfo);
  const lastError = useChatStore((s) => s.lastError);
  const setConnectionStatus = useChatStore((s) => s.setConnectionStatus);
  const setBackendInfo = useChatStore((s) => s.setBackendInfo);
  const setError = useChatStore((s) => s.setError);

  /**
   * The complaint this poll is responsible for, so it knows what it may take down.
   *
   * `lastError` is a single slot shared with the WebSocket's ERROR handler, a message that could
   * not be sent and a refused `/clear`. This poll succeeds every five seconds, so ending its success
   * path with `setError(null)` erased all of those within five seconds of appearing - an error would
   * show and vanish with nothing having worked. Clearing is still right when the engine this poll
   * complained about has come back, so it judges the slot rather than blindly overwriting it: only
   * the message it wrote itself, still in the slot, is taken down.
   */
  const ownErrorRef = useRef<string | null>(null);

  const raiseError = (message: string) => {
    ownErrorRef.current = message;
    setError(message);
  };

  const checkStatus = useCallback(async () => {
    try {
      await initSessionAuth();
      // 1. Check health
      const health = await api.getHealth();
      if (health.status !== "ok") {
        setConnectionStatus("ERROR");
        raiseError(`Unhealthy backend status: ${health.status}`);
        return;
      }

      // 2. Check detailed status
      const status = await api.getStatus();
      setBackendInfo(status);
      setConnectionStatus("CONNECTED");
      // Read from the store rather than from the subscribed `lastError`: this closure is not rebuilt
      // when the slot changes, so the value it closed over can be several errors out of date.
      const mine = ownErrorRef.current;
      if (mine !== null && useChatStore.getState().lastError === mine) {
        ownErrorRef.current = null;
        setError(null);
      }
    } catch (err: unknown) {
      setConnectionStatus("DISCONNECTED");
      raiseError(getErrorMessage(err, "Cannot connect to MJ Engine backend."));
    }
  }, [setConnectionStatus, setBackendInfo, setError]);

  useEffect(() => {
    // Initial check
    checkStatus();

    // Periodic polling for status/recovery
    const intervalId = setInterval(checkStatus, pollIntervalMs);
    return () => clearInterval(intervalId);
  }, [checkStatus, pollIntervalMs]);

  return {
    connectionStatus,
    backendInfo,
    lastError,
    checkStatus,
  };
}
