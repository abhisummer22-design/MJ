import type { MJActivity } from "../sphere/activityProfiles";
import type { BackendStatusResponse } from "../../types/api";
import type { MJVoicePhase } from "./MJVoiceCore";

/**
 * The orb's phase from what MJ is actually doing.
 *
 * The engine's `setState` throws on anything outside its four phases, so this is total by
 * construction: every input maps to one of them. It follows the same precedence as
 * `useMJActivity` - speaking beats thinking beats listening - because that is the order in
 * which things are actually true.
 *
 * "Listening" is the one place this reads more than `activity`: the classic dashboard folds it
 * into idle (it only shows up as the reason text), so it comes from the voice status directly.
 * Offline has no phase of its own: it shows as idle, and `dormantFor` says the orb should rest.
 */
export function phaseFor(activity: MJActivity, voiceStatus: string | null): MJVoicePhase {
  if (activity === "speaking") return "speaking";
  if (activity === "thinking") return "thinking";
  if (activity === "idle" && voiceStatus === "listening") return "listening";
  return "idle";
}

/**
 * Whether MJ is unavailable, so the orb's idle look should read as asleep (scattered particles)
 * instead of standing formed. That is the engine being unreachable, or no AI reachable behind it
 * (the header's "AI Offline", decided the same way as that badge): either way MJ cannot answer.
 *
 * The engine only applies this to the idle phase. If MJ is listening, thinking or speaking the
 * orb shows that, whatever this says.
 */
export function dormantFor(
  activity: MJActivity,
  ai: Pick<BackendStatusResponse, "ai_configured" | "ai_reachable"> | null,
): boolean {
  if (activity === "offline") return true;
  return !(ai?.ai_configured && ai?.ai_reachable);
}
