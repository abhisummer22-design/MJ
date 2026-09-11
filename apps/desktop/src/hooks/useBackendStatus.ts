/**
 * Hook to manage and monitor backend engine health & status.
 */

import { useEffect, useCallback } from "react";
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

  const checkStatus = useCallback(async () => {
    try {
      await initSessionAuth();
      // 1. Check health
      const health = await api.getHealth();
      if (health.status !== "ok") {
        setConnectionStatus("ERROR");
        setError(`Unhealthy backend status: ${health.status}`);
        return;
      }

      // 2. Check detailed status
      const status = await api.getStatus();
      setBackendInfo(status);
      setConnectionStatus("CONNECTED");
      setError(null);
    } catch (err: unknown) {
      setConnectionStatus("DISCONNECTED");
      setError(getErrorMessage(err, "Cannot connect to MJ Engine backend."));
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
