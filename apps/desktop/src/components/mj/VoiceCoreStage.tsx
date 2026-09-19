import React, { Suspense, lazy } from "react";
import { PanelErrorBoundary } from "../common/PanelErrorBoundary";
import { useChatStore } from "../../state/chatStore";
import type { MJActivity } from "../sphere/activityProfiles";
import type { MJVoiceCoreOptions } from "./MJVoiceCore";
import { dormantFor, phaseFor } from "./phaseFor";
import "./mj-orb.css";

/**
 * Loaded on demand, like the classic sphere: the orb engine is only needed once this style is
 * chosen, so anyone staying on the classic sphere pays nothing for it at startup.
 */
const MJVoiceCore = lazy(() => import("./MJVoiceCore"));

/**
 * The engine reads its options once, at mount. `controls: false` is the orb's own guidance for
 * embedding it in a dashboard (its mic and state buttons would compete with MJ's real voice
 * controls). Its settings panel stays on and keeps its own saved look.
 */
const ORB_OPTIONS: MJVoiceCoreOptions = { controls: false, title: "MJ" };

interface VoiceCoreStageProps {
  activity: MJActivity;
}

/**
 * The voice-core orb, in the dashboard's centre stage in place of the classic sphere.
 *
 * It is driven by the same real state the classic sphere reads, so it says what MJ is doing
 * rather than playing an animation. It is not fed live microphone or playback audio: those
 * streams are private to the voice client, and exposing them is a change to the voice path.
 *
 * What it shows:
 * - MJ unavailable (engine unreachable, or the header's "AI Offline"): the particles scatter
 *   into a cloud. It is not dimmed, so this is how the orb looks when nothing can answer.
 * - Available and idle: the figure stands formed, with no glow.
 * - Listening, thinking, speaking: the figure with its glow on.
 */
export const VoiceCoreStage: React.FC<VoiceCoreStageProps> = ({ activity }) => {
  const voiceStatus = useChatStore((s) => s.voiceStatus);
  const backendInfo = useChatStore((s) => s.backendInfo);
  const dormant = dormantFor(activity, backendInfo);

  return (
    <PanelErrorBoundary
      label="The voice core could not start"
      fallback={(message) => (
        <div className="sphere-container sphere-unavailable">
          <p className="sphere-unavailable-title">Voice core unavailable</p>
          <p className="sphere-unavailable-detail">{message}</p>
          <p className="sphere-unavailable-note">
            Switch back to Classic above. The readouts on the right are still live.
          </p>
        </div>
      )}
    >
      <Suspense fallback={<div className="sphere-container" aria-hidden="true" />}>
        <div
          className="mj-voice-core-host"
          data-testid="voice-core-host"
          data-dormant={dormant ? "true" : "false"}
        >
          <MJVoiceCore state={phaseFor(activity, voiceStatus)} dormant={dormant} options={ORB_OPTIONS} />
        </div>
      </Suspense>
    </PanelErrorBoundary>
  );
};
