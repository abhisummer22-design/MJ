/**
 * Hook for managing real-time WebSocket connection and streaming state.
 */

import { useEffect, useCallback, useRef } from "react";
import { wsService } from "../services/websocket";
import { useChatStore } from "../state/chatStore";
import type { WSServerMessage } from "../types/api";
import { getErrorMessage } from "../utils/errors";

export function useWebSocket() {
  const {
    addMessage,
    startStreamingAssistantMessage,
    appendStreamingDelta,
    finishStreaming,
    finishStreamingWithError,
    setLoading,
    setError,
    addConfirmation,
    removeConfirmation,
    setActiveAgentTask,
    triggerTaskRefresh,
    isStreaming,
    isLoading,
  } = useChatStore();

  const activeReqIdRef = useRef<string | null>(null);

  const handleServerMessage = useCallback(
    (message: WSServerMessage) => {
      switch (message.type) {
        case "RESPONSE_START":
          activeReqIdRef.current = message.request_id;
          startStreamingAssistantMessage(message.request_id);
          setLoading(false);
          break;

        case "TEXT_DELTA":
          if (message.content) {
            appendStreamingDelta(message.request_id, message.content);
          }
          break;

        case "RESPONSE_COMPLETE":
          finishStreaming(message.request_id, message.truncated === true);
          activeReqIdRef.current = null;
          break;

        case "CONFIRMATION_REQUESTED":
        case "CONFIRMATION_REQUIRED":
          addConfirmation({
            confirmation_id: message.confirmation_id,
            task_id: message.task_id,
            step_id: message.step_id,
            tool_name: message.tool_name,
            risk_level: message.risk_level,
            title: message.title || `Confirm action: ${message.tool_name}`,
            description: message.description || message.reason || "Action requires explicit user confirmation.",
            target: message.target || "",
            arguments_summary: message.arguments_summary || {},
            status: message.status || "PENDING",
            created_at: message.created_at || new Date().toISOString(),
          });
          break;

        case "CONFIRMATION_RESOLVED":
          removeConfirmation(message.confirmation_id);
          break;

        case "AGENT_STARTED":
        case "TOOL_STARTED":
        case "VERIFYING":
        case "AGENT_STEP_STARTED":
        case "AGENT_STEP_COMPLETED":
          // Step counts ride only on the step events, so this merges into what is
          // already showing rather than replacing it - otherwise "step 2 of 3" would
          // blank out on the TOOL_STARTED and VERIFYING events in between.
          setActiveAgentTask((previous: Record<string, unknown> | null) => ({
            ...(previous || {}),
            taskId: message.task_id ?? previous?.taskId,
            stepId: message.step_id ?? previous?.stepId,
            toolName: message.tool_name ?? previous?.toolName,
            status: message.type,
            summary: message.summary ?? previous?.summary,
            description: message.description ?? previous?.description,
            completedSteps: message.completed_steps ?? previous?.completedSteps,
            totalSteps: message.total_steps ?? previous?.totalSteps,
          }));
          break;

        case "AGENT_COMPLETED":
        case "AGENT_ABORTED":
        case "AGENT_FAILED":
        case "AGENT_CANCELLED":
          setActiveAgentTask(null);
          triggerTaskRefresh();
          break;

        case "ERROR":
          setError(message.error.message);
          if (activeReqIdRef.current) {
            finishStreamingWithError(activeReqIdRef.current, message.error.message);
            activeReqIdRef.current = null;
          }
          setLoading(false);
          break;
      }
    },
    [
      startStreamingAssistantMessage,
      appendStreamingDelta,
      finishStreamingWithError,
      finishStreaming,
      addConfirmation,
      removeConfirmation,
      setActiveAgentTask,
      triggerTaskRefresh,
      setLoading,
      setError,
    ]
  );

  useEffect(() => {
    wsService.connect();
    const unsubscribe = wsService.onMessage(handleServerMessage);

    return () => {
      unsubscribe();
    };
  }, [handleServerMessage]);

  const sendStreamingMessage = useCallback(
    (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || isStreaming || isLoading) {
        return;
      }

      setError(null);
      setLoading(true);

      // Add user message
      addMessage("user", trimmed);

      try {
        const reqId = wsService.sendUserInput(trimmed);
        activeReqIdRef.current = reqId;
      } catch (err) {
        setLoading(false);
        setError(getErrorMessage(err, "Failed to send message over WebSocket"));
      }
    },
    [addMessage, isStreaming, isLoading, setError, setLoading]
  );

  const interrupt = useCallback(() => {
    const reqId = activeReqIdRef.current;
    if (!reqId) {
      return;
    }
    wsService.sendInterrupt(reqId);
    // The engine still sends RESPONSE_COMPLETE for the stopped turn, which closes the
    // bubble and clears the busy state - don't pre-empt it here, or partial text that
    // is still in flight would land after the message was already finalized.
  }, []);

  return {
    sendStreamingMessage,
    interrupt,
    isStreaming,
    isLoading,
  };
}
