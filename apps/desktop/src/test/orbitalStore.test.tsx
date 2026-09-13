import { describe, it, expect, beforeEach, afterEach } from "vitest";
import { render, screen, act } from "@testing-library/react";
import { useOrbitalStore, DEFAULT_ORBITAL_CONFIG, STORAGE_KEY } from "../state/orbitalStore";
import { DashboardPanel } from "../components/dashboard/DashboardPanel";
import { useChatStore } from "../state/chatStore";

describe("Orbital Store and Dashboard Sync", () => {
  beforeEach(() => {
    localStorage.clear();
    act(() => {
      useOrbitalStore.getState().resetConfig();
      useChatStore.setState({
        connectionStatus: "CONNECTED",
        messages: [],
        pendingConfirmations: [],
        lastError: null,
        backendInfo: null,
      });
    });
  });

  afterEach(() => {
    localStorage.clear();
  });

  it("loads default configuration when localStorage is empty", () => {
    const state = useOrbitalStore.getState();
    expect(state.config.shapeMorph).toBe("sphere");
    expect(state.config.colorTheme).toBe("orbital");
    expect(state.config.radius).toBe(3.0);
    expect(state.config.particleCount).toBe(16000);
    expect(state.config.backgroundStarfield).toBe(true);
  });

  it("persists updated configuration via saveConfig", () => {
    let result = false;
    act(() => {
      result = useOrbitalStore.getState().saveConfig({
        ...DEFAULT_ORBITAL_CONFIG,
        shapeMorph: "torus",
        colorTheme: "cyan",
        radius: 4.2,
        interactionMode: "vortex",
        backgroundStarfield: false,
      });
    });

    expect(result).toBe(true);
    const state = useOrbitalStore.getState();
    expect(state.config.shapeMorph).toBe("torus");
    expect(state.config.colorTheme).toBe("cyan");
    expect(state.config.radius).toBe(4.2);
    expect(state.config.interactionMode).toBe("vortex");
    expect(state.config.backgroundStarfield).toBe(false);

    const raw = localStorage.getItem(STORAGE_KEY);
    expect(raw).not.toBeNull();
    const parsed = JSON.parse(raw!);
    expect(parsed.shapeMorph).toBe("torus");
    expect(parsed.colorTheme).toBe("cyan");
    expect(parsed.radius).toBe(4.2);
    expect(parsed.interactionMode).toBe("vortex");
    expect(parsed.backgroundStarfield).toBe(false);
  });

  it("updates state via setConfig without necessarily persisting if draft", () => {
    act(() => {
      useOrbitalStore.getState().setConfig({
        ...DEFAULT_ORBITAL_CONFIG,
        shapeMorph: "helix",
        colorTheme: "solar",
      });
    });

    expect(useOrbitalStore.getState().config.shapeMorph).toBe("helix");
    expect(useOrbitalStore.getState().config.colorTheme).toBe("solar");
  });

  it("resets configuration to default via resetConfig", () => {
    act(() => {
      useOrbitalStore.getState().saveConfig({
        ...DEFAULT_ORBITAL_CONFIG,
        shapeMorph: "cube",
        colorTheme: "cyberpunk",
      });
      useOrbitalStore.getState().resetConfig();
    });

    const state = useOrbitalStore.getState();
    expect(state.config.shapeMorph).toBe("sphere");
    expect(state.config.colorTheme).toBe("orbital");
  });

  it("DashboardPanel immediately reflects saved orbital configuration reactively", () => {
    render(<DashboardPanel />);

    const stage = screen.getByTestId("dashboard-stage");
    expect(stage.getAttribute("data-shape")).toBe("sphere");
    expect(stage.getAttribute("data-theme")).toBe("orbital");
    expect(stage.getAttribute("data-radius")).toBe("3");
    expect(stage.getAttribute("data-starfield")).toBe("true");

    act(() => {
      useOrbitalStore.getState().saveConfig({
        ...DEFAULT_ORBITAL_CONFIG,
        shapeMorph: "spiral",
        colorTheme: "emerald",
        radius: 3.8,
        interactionMode: "attract",
        backgroundStarfield: false,
      });
    });

    expect(stage.getAttribute("data-shape")).toBe("spiral");
    expect(stage.getAttribute("data-theme")).toBe("emerald");
    expect(stage.getAttribute("data-radius")).toBe("3.8");
    expect(stage.getAttribute("data-interaction")).toBe("attract");
    expect(stage.getAttribute("data-starfield")).toBe("false");
  });
});
