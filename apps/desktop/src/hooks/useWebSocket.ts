/**
 * Hook for managing real-time WebSocket connection and streaming state.
 */

import { useEffect, useCallback, useRef } from "react";
import { initSessionAuth } from "../services/auth";
import { wsService } from "../services/websocket";
import { useChatStore } from "../state/chatStore";
import type { WSAgentEventMessage, WSServerMessage } from "../types/api";
import { getErrorMessage } from "../utils/errors";

/** How long a message waits for the socket to come up before it is reported as not sent. */
const SEND_WAIT_MS = 4000;

/** What the app shows while the socket is away. */
const LOST_CONNECTION_MESSAGE = "Lost connection to the engine. It is reconnecting.";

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
    connectionStatus,
  } = useChatStore();

  const activeReqIdRef = useRef<string | null>(null);

  /**
   * Every request id this client put on the wire, and not yet seen complete.
   *
   * The engine forwards EVERY execution event onto this socket, including turns the user never
   * asked for - an expired confirmation announces itself with a synthetic `resume-*` id. Those
   * ids were never issued here, so this set is what tells the user's own answer apart from a
   * background one that happens to be talking at the same time.
   */
  const issuedRequestIdsRef = useRef<Set<string>>(new Set());

  /**
   * The agent run whose progress the task card is currently showing.
   *
   * Every agent event goes to one card, so without this a background run's progress overwrites the
   * live turn's card and its completion wipes it. Only the run that owns the card may retire it.
   */
  const activeAgentRunIdRef = useRef<string | null>(null);

  /** What the socket said about itself when it went away, so it can take that back when it returns. */
  const lostConnectionErrorRef = useRef<string | null>(null);

  /**
   * Whether an agent event belongs to a run this card should show.
   *
   * Keyed on the agent run id, not the request id. Only `AGENT_STARTED` carries a `request_id` - the
   * events the loop emits while actually working (VERIFYING, AGENT_STEP_STARTED, TOOL_STARTED) do
   * not - so a request-id test discarded the live turn's own progress for the whole turn, and the
   * card sat on "Preparing…" with no step count and no tool name until it finished.
   */
  const adoptAgentEvent = useCallback((message: WSAgentEventMessage): boolean => {
    const runId = typeof message.agent_run_id === "string" ? message.agent_run_id : undefined;
    const tracked = activeAgentRunIdRef.current;

    // The run this card is already showing.
    if (tracked !== null && runId === tracked) {
      return true;
    }

    if (tracked === null) {
      // Nothing is being shown, so this is the run to start showing - including events that carry no
      // run id at all, of which there are several.
      if (runId) {
        activeAgentRunIdRef.current = runId;
      }
      return true;
    }

    // A different run while ours is showing. Only worth taking over when nothing is in flight.
    const { isStreaming, isLoading } = useChatStore.getState();
    return !isStreaming && !isLoading;
  }, []);

  const handleServerMessage = useCallback(
    (message: WSServerMessage) => {
      switch (message.type) {
        case "RESPONSE_START": {
          const isOurRequest = issuedRequestIdsRef.current.has(message.request_id);

          if (isOurRequest) {
            activeReqIdRef.current = message.request_id;
            startStreamingAssistantMessage(message.request_id);
            setLoading(false);
            break;
          }

          // A turn this client never started. With nothing in flight it is worth showing - that is
          // how a background update reaches the user - but it gets its own bubble and must NOT
          // become the active request: interrupt() reads that ref, so taking it over would make the
          // stop button stop the user's answer instead of the background turn.
          const { isStreaming, isLoading } = useChatStore.getState();
          if (!isStreaming && !isLoading) {
            startStreamingAssistantMessage(message.request_id);
          }
          // Otherwise the user is mid-answer and this arrived alongside. Dropping it is the safe
          // reading: the engine defers these notices until the chat is free, so silence here means
          // a notice waits rather than one landing inside a live answer.
          break;
        }

        case "TEXT_DELTA":
          if (message.content) {
            appendStreamingDelta(message.request_id, message.content);
          }
          break;

        case "RESPONSE_COMPLETE": {
          const wasOurRequest = issuedRequestIdsRef.current.delete(message.request_id);
          finishStreaming(message.request_id, message.truncated === true);
          // Only the turn we were actually waiting on may retire the active request. A background
          // turn finishing alongside a live answer used to clear this, and the stop button then did
          // nothing at all.
          if (activeReqIdRef.current === message.request_id) {
            activeReqIdRef.current = null;
          }
          // RESPONSE_START is only sent once there is text to send, so a turn that answers with
          // nothing never opens a bubble. Release our own pending flag for it, or the composer
          // stays stuck on "working" forever. Only for a request we issued - a background
          // completion must not declare a still-running turn finished.
          if (wasOurRequest) {
            setLoading(false);
          }
          break;
        }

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
          // A background run's progress used to overwrite the live turn's card, because every agent
          // event lands in the same one.
          if (!adoptAgentEvent(message)) {
            break;
          }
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
          // Only the run whose progress this card is showing may retire it. A background run
          // finishing beside a live one used to wipe the card the user was watching.
          if (
            // Clear when this is the run whose progress the card is showing - but also clear when the
            // run could not be identified at all. Several terminal events carry no agent_run_id
            // (AGENT_CANCELLED from the confirmation flow among them), so the card can be showing a
            // run this client never learned the id of; there is then nothing to match against and the
            // card would sit there claiming MJ was still working long after it finished. Only a
            // *known* other run is left alone, which is the background case.
            activeAgentRunIdRef.current === null ||
            message.agent_run_id === undefined ||
            message.agent_run_id === activeAgentRunIdRef.current
          ) {
            activeAgentRunIdRef.current = null;
            setActiveAgentTask(null);
          }
          triggerTaskRefresh();
          break;

        case "ERROR": {
          setError(message.error.message);
          const isOurRequest = issuedRequestIdsRef.current.delete(message.request_id);
          const { isStreaming } = useChatStore.getState();
          // An error carries the id of the turn it belongs to. Honouring that is what stops a
          // background turn's failure from being painted onto the answer the user is reading.
          // "unknown" is the engine's placeholder for errors it cannot attribute at all (invalid
          // JSON, a failure before a request id existed) - those still belong to what is on screen.
          const targetsTheActiveStream =
            activeReqIdRef.current !== null &&
            (message.request_id === activeReqIdRef.current || message.request_id === "unknown");

          if (targetsTheActiveStream && isStreaming) {
            finishStreamingWithError(activeReqIdRef.current as string, message.error.message);
            activeReqIdRef.current = null;
            setLoading(false);
          } else if (isOurRequest) {
            // Our turn failed before it opened a bubble (no text had streamed yet), so there is
            // nothing to finalise - but the composer must stop waiting.
            setLoading(false);
          }
          break;
        }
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
      adoptAgentEvent,
    ]
  );

  useEffect(() => {
    let cancelled = false;

    // Wait for the session token before the first attempt. An attempt without it is refused, and
    // used to burn the whole retry budget while the engine was still starting.
    void initSessionAuth()
      .catch(() => null)
      .then(() => {
        if (!cancelled) {
          wsService.connect();
        }
      });
    const unsubscribe = wsService.onMessage(handleServerMessage);

    return () => {
      cancelled = true;
      unsubscribe();
    };
  }, [handleServerMessage]);

  // A socket that dies mid-turn must not leave the app locked. Nothing in the streaming flags is
  // cleared by anything except a server message, so a dropped connection left `isStreaming` true
  // forever: the composer stayed disabled, Stop aimed at a request that no longer existed, and
  // every later message was silently discarded. Restarting the app was the only way out.
  useEffect(() => {
    const unsubscribeStatus = wsService.onStatusChange((status) => {
      if (status === "CONNECTED") {
        // The socket is back, so the complaint it made about itself is no longer true and would
        // otherwise sit in the banner saying it is still reconnecting. Only its own, though: an
        // error from a failed send or a refused /clear is not the socket's to clear, and the health
        // poll no longer clears errors it did not cause either (useBackendStatus).
        const mine = lostConnectionErrorRef.current;
        if (mine !== null && useChatStore.getState().lastError === mine) {
          lostConnectionErrorRef.current = null;
          setError(null);
        }
        return;
      }
      if (status !== "DISCONNECTED") {
        return;
      }
      const state = useChatStore.getState();
      if (!state.isStreaming && !state.isLoading) {
        return;
      }
      const reqId = activeReqIdRef.current;
      if (reqId && state.isStreaming) {
        finishStreamingWithError(reqId, "Lost connection to the engine before the reply finished.");
      }
      activeReqIdRef.current = null;
      activeAgentRunIdRef.current = null;
      issuedRequestIdsRef.current.clear();
      setLoading(false);
      setActiveAgentTask(null);
      lostConnectionErrorRef.current = LOST_CONNECTION_MESSAGE;
      setError(LOST_CONNECTION_MESSAGE);
    });

    return () => unsubscribeStatus();
  }, [finishStreamingWithError, setLoading, setError, setActiveAgentTask]);

  // The status poll is what notices the engine coming up. If the socket is not open by then (it may
  // have been trying from before the engine existed), start it now rather than waiting out a backoff.
  useEffect(() => {
    if (connectionStatus === "CONNECTED") {
      wsService.ensureConnected();
    }
  }, [connectionStatus]);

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

      // The socket may still be coming up (just after launch, or after a network blip), so give it
      // a moment instead of failing the message with "connect before sending".
      void wsService
        .whenOpen(SEND_WAIT_MS)
        .then(() => {
          const reqId = wsService.sendUserInput(trimmed);
          activeReqIdRef.current = reqId;
          issuedRequestIdsRef.current.add(reqId);
        })
        .catch((err: unknown) => {
          setLoading(false);
          setError(getErrorMessage(err, "Failed to send message over WebSocket"));
        });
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
