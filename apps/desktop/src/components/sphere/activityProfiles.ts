/**
 * What each of MJ's states looks like on the sphere.
 *
 * The mapping is meant to be readable from across the room without reading any text:
 * offline is grey and nearly still, idle breathes slowly in cobalt, thinking churns fast
 * and violet, speaking pulses bright cyan. Values are interpolated between profiles
 * rather than swapped, so a state change reads as the sphere *becoming* something else.
 */

export type MJActivity = "offline" | "idle" | "thinking" | "speaking";

export interface ActivityProfile {
  /** Palette blended top → middle → bottom across the sphere. */
  palette: [string, string, string];
  /** How far the noise field pushes particles off the sphere surface. */
  noiseIntensity: number;
  /** How quickly the noise field itself evolves. */
  noiseSpeed: number;
  /** Idle spin, in radians per second. */
  rotationSpeed: number;
  /** Breathing rate of the whole sphere. */
  pulseSpeed: number;
  /** Depth of that breathing. */
  pulseAmount: number;
  /** Particle sprite size. */
  particleSize: number;
  /** Opacity of the sprite, which is what makes offline read as "dimmed". */
  opacity: number;
  /** Colour of the ambient glow behind the sphere. */
  glow: string;
  /** Short label shown on the HUD. */
  label: string;
  /** One line saying what MJ is actually doing. */
  caption: string;
}

export const ACTIVITY_PROFILES: Record<MJActivity, ActivityProfile> = {
  offline: {
    palette: ["#64748b", "#334155", "#94a3b8"],
    noiseIntensity: 0.06,
    noiseSpeed: 0.15,
    rotationSpeed: 0.06,
    pulseSpeed: 0.25,
    pulseAmount: 0.012,
    particleSize: 0.032,
    opacity: 0.45,
    glow: "rgba(100, 116, 139, 0.10)",
    label: "OFFLINE",
    caption: "Engine unreachable",
  },
  idle: {
    palette: ["#60a5fa", "#2563eb", "#e0f2fe"],
    noiseIntensity: 0.18,
    noiseSpeed: 0.45,
    rotationSpeed: 0.25,
    pulseSpeed: 0.7,
    pulseAmount: 0.03,
    particleSize: 0.038,
    opacity: 0.82,
    glow: "rgba(59, 130, 246, 0.18)",
    label: "IDLE",
    caption: "Listening for your next request",
  },
  thinking: {
    palette: ["#c084fc", "#7c3aed", "#22d3ee"],
    noiseIntensity: 0.62,
    noiseSpeed: 1.9,
    rotationSpeed: 0.85,
    pulseSpeed: 2.4,
    pulseAmount: 0.05,
    particleSize: 0.042,
    opacity: 0.95,
    glow: "rgba(147, 51, 234, 0.26)",
    label: "THINKING",
    caption: "Working on it",
  },
  speaking: {
    palette: ["#67e8f9", "#0891b2", "#ffffff"],
    noiseIntensity: 0.34,
    noiseSpeed: 1.1,
    rotationSpeed: 0.45,
    pulseSpeed: 4.2,
    pulseAmount: 0.09,
    particleSize: 0.046,
    opacity: 1.0,
    glow: "rgba(34, 211, 238, 0.30)",
    label: "SPEAKING",
    caption: "Replying now",
  },
};

/** Blend two profiles, used to animate across a state change instead of snapping. */
export function lerpProfile(from: ActivityProfile, to: ActivityProfile, t: number): ActivityProfile {
  const mix = (a: number, b: number) => a + (b - a) * t;
  return {
    // Colours are crossfaded on the GPU-side buffer instead, so the target palette wins
    // as soon as the transition starts and the buffer catches up smoothly.
    palette: t > 0.5 ? to.palette : from.palette,
    noiseIntensity: mix(from.noiseIntensity, to.noiseIntensity),
    noiseSpeed: mix(from.noiseSpeed, to.noiseSpeed),
    rotationSpeed: mix(from.rotationSpeed, to.rotationSpeed),
    pulseSpeed: mix(from.pulseSpeed, to.pulseSpeed),
    pulseAmount: mix(from.pulseAmount, to.pulseAmount),
    particleSize: mix(from.particleSize, to.particleSize),
    opacity: mix(from.opacity, to.opacity),
    glow: t > 0.5 ? to.glow : from.glow,
    label: to.label,
    caption: to.caption,
  };
}
