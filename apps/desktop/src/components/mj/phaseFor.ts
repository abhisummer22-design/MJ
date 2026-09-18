import type { MJActivity } from "../sphere/activityProfiles";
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
 * Offline has no phase of its own; the host is dimmed instead (see mj-orb.css).
 */
export function phaseFor(activity: MJActivity, voiceStatus: string | null): MJVoicePhase {
  if (activity === "speaking") return "speaking";
  if (activity === "thinking") return "thinking";
  if (activity === "idle" && voiceStatus === "listening") return "listening";
  return "idle";
}
