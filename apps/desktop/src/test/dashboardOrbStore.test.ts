import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import {
  DEFAULT_ORB_STYLE,
  ORB_STYLE_STORAGE_KEY,
  loadSavedOrbStyle,
  useDashboardOrbStore,
} from "../state/dashboardOrbStore";
import { DEFAULT_ORBITAL_CONFIG, STORAGE_KEY as ORBITAL_STORAGE_KEY, useOrbitalStore } from "../state/orbitalStore";

describe("dashboard orb style", () => {
  beforeEach(() => {
    localStorage.clear();
    useDashboardOrbStore.setState({ style: DEFAULT_ORB_STYLE });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("stays on the classic sphere until someone switches", () => {
    expect(DEFAULT_ORB_STYLE).toBe("classic");
    expect(loadSavedOrbStyle()).toBe("classic");
  });

  it("restores the style that was saved", () => {
    localStorage.setItem(ORB_STYLE_STORAGE_KEY, "voice-core");

    expect(loadSavedOrbStyle()).toBe("voice-core");
  });

  it("falls back to classic when the saved value is not a style it knows", () => {
    localStorage.setItem(ORB_STYLE_STORAGE_KEY, "hologram");

    expect(loadSavedOrbStyle()).toBe("classic");
  });

  it("remembers a switch across restarts", () => {
    useDashboardOrbStore.getState().setStyle("voice-core");

    expect(useDashboardOrbStore.getState().style).toBe("voice-core");
    expect(localStorage.getItem(ORB_STYLE_STORAGE_KEY)).toBe("voice-core");
  });

  it("still switches when storage is unavailable, it just is not remembered", () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota exceeded");
    });

    useDashboardOrbStore.getState().setStyle("voice-core");

    expect(useDashboardOrbStore.getState().style).toBe("voice-core");
  });

  it("never touches the classic sphere's settings, in either direction", () => {
    /* The classic look lives in Orbital Studio's own store. Switching orbs must leave it
       exactly as it was, so going back finds every setting where it was left. */
    const saved = { ...DEFAULT_ORBITAL_CONFIG, shapeMorph: "torus" as const, radius: 4.2 };
    useOrbitalStore.getState().saveConfig(saved);
    const rawBefore = localStorage.getItem(ORBITAL_STORAGE_KEY);
    const configBefore = { ...useOrbitalStore.getState().config };

    useDashboardOrbStore.getState().setStyle("voice-core");
    useDashboardOrbStore.getState().setStyle("classic");

    expect(localStorage.getItem(ORBITAL_STORAGE_KEY)).toBe(rawBefore);
    expect(useOrbitalStore.getState().config).toEqual(configBefore);
  });
});
