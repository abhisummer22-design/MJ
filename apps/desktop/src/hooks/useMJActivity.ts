import { useChatStore } from "../state/chatStore";
import type { MJActivity } from "../components/sphere/activityProfiles";

export interface MJActivitySnapshot {
  activity: MJActivity;
  /** What the state was derived from, so the dashboard can show the reason, not just a colour. */
  reason: string;
  taskLabel: string | null;
  taskProgress: { completed: number; total: number } | null;
  pendingConfirmations: number;
  messageCount: number;
}

/**
 * Derive MJ's current activity from state MJ already tracks.
 *
 * Every state here is read from something real, in the order that matters most:
 * disconnected beats everything (nothing else is true if the engine is unreachable),
 * streaming means tokens are arriving right now, an agent step or a pending request means
 * work is in flight, and what is left is genuinely idle.
 *
 * One honest limitation: "speaking" tracks the reply being produced, not audio coming out
 * of the speakers. Voice status currently lives inside the voice panel's own hook rather
 * than in shared state, so the dashboard cannot see it; wiring that up is a change to the
 * voice path, not something to fake here with a guess.
 */
export function useMJActivity(): MJActivitySnapshot {
  const connectionStatus = useChatStore((s) => s.connectionStatus);
  const isStreaming = useChatStore((s) => s.isStreaming);
  const isLoading = useChatStore((s) => s.isLoading);
  const activeAgentTask = useChatStore((s) => s.activeAgentTask);
  const pendingConfirmations = useChatStore((s) => s.pendingConfirmations);
  const messages = useChatStore((s) => s.messages);
  const voiceStatus = useChatStore((s) => s.voiceStatus);

  // `status` holds the event type that last touched the card (AGENT_STARTED, TOOL_STARTED,
// AGENT_STEP_COMPLETED...). It was compared against "COMPLETED", a value that never occurs there, so
// the check could never say "not running" - the indicator relied entirely on the card being cleared.
// These are the names the engine actually ends a run with.
const TERMINAL_AGENT_STATUSES = new Set([
  "AGENT_COMPLETED",
  "AGENT_ABORTED",
  "AGENT_FAILED",
  "AGENT_CANCELLED",
  "COMPLETED",
]);

const taskRunning =
  Boolean(activeAgentTask?.taskId) && !TERMINAL_AGENT_STATUSES.has(String(activeAgentTask?.status));

  let activity: MJActivity;
  let reason: string;

  if (connectionStatus !== "CONNECTED") {
    activity = "offline";
    reason = connectionStatus === "CONNECTING" ? "Reconnecting to the engine" : "Engine not reachable";
  } else if (voiceStatus === "speaking" || isStreaming) {
    activity = "speaking";
    reason = voiceStatus === "speaking" ? "Speaking live response" : "Streaming a reply";
  } else if (taskRunning || voiceStatus === "processing") {
    activity = "thinking";
    reason = activeAgentTask?.description || activeAgentTask?.toolName || "Processing request";
  } else if (voiceStatus === "connecting") {
    activity = "thinking";
    reason = "Connecting audio stream";
  } else if (voiceStatus === "listening") {
    activity = "idle";
    reason = "Listening for your voice";
  } else if (isLoading) {
    activity = "thinking";
    reason = "Waiting on the model";
  } else {
    activity = "idle";
    reason = "Nothing in flight";
  }

  const completed = activeAgentTask?.completedSteps;
  const total = activeAgentTask?.totalSteps;

  return {
    activity,
    reason,
    taskLabel: taskRunning ? activeAgentTask?.toolName || activeAgentTask?.description || null : null,
    taskProgress:
      typeof completed === "number" && typeof total === "number" && total > 0 ? { completed, total } : null,
    pendingConfirmations: pendingConfirmations.length,
    messageCount: messages.length,
  };
}
