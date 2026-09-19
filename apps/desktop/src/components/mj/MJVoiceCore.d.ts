// Type shim for MJVoiceCore.jsx, which is vendored from the mj-voice-core package with a few
// changes for the dashboard (`dormant`, `idleGlow`; see the notes at the top of mj-core.mjs and
// MJVoiceCore.jsx). The app compiles under `strict` without `allowJs`, so a TypeScript file
// importing that plain-JS component needs its shape declared here. Declarations only: to update
// the orb, replace MJVoiceCore.jsx and mj-core.mjs with the new versions, re-apply those changes,
// and adjust this file if its API changed.
import type { CSSProperties, ForwardRefExoticComponent, RefAttributes } from "react";

/** The four states the orb can show. The engine's `setState` throws on anything else. */
export type MJVoicePhase = "idle" | "listening" | "thinking" | "speaking";

/** Read once, when the orb mounts. */
export interface MJVoiceCoreOptions {
  title?: string;
  subtitle?: string;
  header?: boolean;
  controls?: boolean;
  settings?: boolean;
  mode?: MJVoicePhase | "auto";
  /** Start dormant (see `MJVoiceCoreProps.dormant`). The component sets this from its own prop. */
  dormant?: boolean;
  config?: Record<string, unknown> | null;
  storageKey?: string | null;
  quality?: "auto" | "high" | "medium" | "low";
  fonts?: boolean;
}

/** The engine's imperative API, available through the component's ref. */
export interface MJVoiceCoreHandle {
  setState(state: MJVoicePhase | "auto"): void;
  getState(): { mode: MJVoicePhase | "auto"; phase: MJVoicePhase; intensity: string };
  setDormant(dormant: boolean): void;
  attachInput(source: MediaStream | AudioNode): () => void;
  attachOutput(source: AudioNode | MediaStream | HTMLMediaElement): () => void;
  setInputLevel(level: number): void;
  setOutputLevel(level: number): void;
  useMicrophone(): Promise<void>;
  stopMicrophone(): void;
  setConfig(partial: Record<string, unknown>, options?: { save?: boolean }): void;
  getConfig(): Record<string, unknown>;
  resetConfig(): void;
  openSettings(): void;
  closeSettings(): void;
  on(event: "phase" | "intensity" | "config", listener: (value: never) => void): () => void;
  destroy(): void;
}

export interface MJVoiceCoreProps {
  state?: MJVoicePhase | "auto";
  /**
   * MJ is unavailable, so the idle phase scatters into particles instead of standing formed.
   * Only the idle phase is affected: listening, thinking and speaking look the same either way.
   */
  dormant?: boolean;
  inputStream?: MediaStream | AudioNode;
  outputNode?: AudioNode | MediaStream | HTMLMediaElement;
  config?: Record<string, unknown> | null;
  options?: MJVoiceCoreOptions;
  onPhase?: (phase: MJVoicePhase) => void;
  className?: string;
  style?: CSSProperties;
}

declare const MJVoiceCore: ForwardRefExoticComponent<MJVoiceCoreProps & RefAttributes<MJVoiceCoreHandle>>;
export default MJVoiceCore;
