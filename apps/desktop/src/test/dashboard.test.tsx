import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, act } from "@testing-library/react";
import { DashboardPanel } from "../components/dashboard/DashboardPanel";
import { ACTIVITY_PROFILES, lerpProfile, type MJActivity } from "../components/sphere/activityProfiles";
import { useChatStore } from "../state/chatStore";
import type { ConnectionStatus } from "../types/api";

/**
 * jsdom has no WebGL, so the sphere's renderer bails out on construction and only the
 * HUD around it renders. That split is deliberate in the component: the readouts carry
 * the same state as the sphere, so what the user is told stays true even where nothing
 * can be drawn - which is exactly what these tests pin down.
 */

function setStoreState(overrides: {
  connectionStatus?: ConnectionStatus;
  isStreaming?: boolean;
  isLoading?: boolean;
  activeAgentTask?: Record<string, unknown> | null;
}) {
  act(() => {
    useChatStore.setState({
      connectionStatus: overrides.connectionStatus ?? "CONNECTED",
      isStreaming: overrides.isStreaming ?? false,
      isLoading: overrides.isLoading ?? false,
      activeAgentTask: (overrides.activeAgentTask ?? null) as never,
    });
  });
}

describe("DashboardPanel", () => {
  beforeEach(() => {
    setStoreState({});
    act(() => {
      useChatStore.setState({ messages: [], pendingConfirmations: [], lastError: null, backendInfo: null });
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders nothing when closed", () => {
    const { container } = render(<DashboardPanel open={false} onClose={vi.fn()} />);

    expect(container.firstChild).toBeNull();
  });

  it("reports idle when connected with nothing in flight", () => {
    setStoreState({ connectionStatus: "CONNECTED" });

    render(<DashboardPanel open onClose={vi.fn()} />);

    expect(screen.getAllByText("IDLE").length).toBeGreaterThan(0);
  });

  it("reports offline when the engine is unreachable", () => {
    setStoreState({ connectionStatus: "DISCONNECTED" });

    render(<DashboardPanel open onClose={vi.fn()} />);

    expect(screen.getAllByText("OFFLINE").length).toBeGreaterThan(0);
    // Appears twice by design: once as the caption under the sphere, once in the STATE
    // readout, so the reason is visible whether or not the sphere can be drawn.
    expect(screen.getAllByText("Engine not reachable").length).toBeGreaterThan(0);
  });

  it("reports speaking while a reply is streaming", () => {
    setStoreState({ isStreaming: true });

    render(<DashboardPanel open onClose={vi.fn()} />);

    expect(screen.getAllByText("SPEAKING").length).toBeGreaterThan(0);
  });

  it("reports thinking while waiting on the model", () => {
    setStoreState({ isLoading: true });

    render(<DashboardPanel open onClose={vi.fn()} />);

    expect(screen.getAllByText("THINKING").length).toBeGreaterThan(0);
  });

  it("reports thinking while an agent task is running, and names the tool", () => {
    setStoreState({
      activeAgentTask: { taskId: "t1", toolName: "system.open_application", status: "RUNNING" },
    });

    render(<DashboardPanel open onClose={vi.fn()} />);

    expect(screen.getAllByText("THINKING").length).toBeGreaterThan(0);
    expect(screen.getAllByText("system.open_application").length).toBeGreaterThan(0);
  });

  it("treats being offline as more important than anything else in flight", () => {
    /* A stale isStreaming flag with a dead connection must not read as "speaking" - the
       engine cannot be saying anything if it cannot be reached. */
    setStoreState({ connectionStatus: "DISCONNECTED", isStreaming: true, isLoading: true });

    render(<DashboardPanel open onClose={vi.fn()} />);

    expect(screen.getAllByText("OFFLINE").length).toBeGreaterThan(0);
    expect(screen.queryByText("SPEAKING")).toBeNull();
  });

  it("shows step progress for a running task", () => {
    setStoreState({
      activeAgentTask: { taskId: "t1", toolName: "web.search", status: "RUNNING", completedSteps: 2, totalSteps: 5 },
    });

    render(<DashboardPanel open onClose={vi.fn()} />);

    expect(screen.getByText("2/5")).toBeInTheDocument();
  });

  it("flags pending confirmations, since those are waiting on the user", () => {
    act(() => {
      useChatStore.setState({
        pendingConfirmations: [{ confirmation_id: "c1" }, { confirmation_id: "c2" }] as never,
      });
    });

    render(<DashboardPanel open onClose={vi.fn()} />);

    const value = screen.getByText("2");
    expect(value.className).toContain("dashboard-value-alert");
  });

  it("closes when the close button is pressed", () => {
    const onClose = vi.fn();
    render(<DashboardPanel open onClose={onClose} />);

    screen.getByLabelText("Close dashboard").click();

    expect(onClose).toHaveBeenCalled();
  });
});

describe("ParticleSphere lifecycle", () => {
  /* jsdom has no WebGL, so the real renderer throws on construction and the component
     takes its no-GL path - which meant an early version of these tests passed whether or
     not the cleanup ran at all. Only WebGLRenderer is replaced here, so the geometry,
     material and texture are the real ones and the disposal path is genuinely exercised.
     The half of the bug that needs a live GPU - a second renderer inheriting a disposed
     context and drawing nothing - was verified by reopening the panel in a dev build. */

  const disposed: string[] = [];

  // jsdom implements neither of these, and the sphere uses both: ResizeObserver to keep
  // the canvas matched to its container, and the 2D context to build the particle sprite.
  // Stubbing them is what lets the component get far enough to exercise its teardown.
  class StubResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  }

  class FakeRenderer {
    constructor(public params: { canvas: HTMLCanvasElement }) {}
    setPixelRatio() {}
    setSize() {}
    render() {}
    dispose() {
      disposed.push("renderer");
    }
  }

  const originalResizeObserver = globalThis.ResizeObserver;

  beforeEach(() => {
    disposed.length = 0;
    globalThis.ResizeObserver = StubResizeObserver as unknown as typeof ResizeObserver;
    vi.doMock("three", async () => {
      const actual = await vi.importActual<typeof import("three")>("three");
      return { ...actual, WebGLRenderer: FakeRenderer };
    });
    vi.resetModules();
  });

  afterEach(() => {
    globalThis.ResizeObserver = originalResizeObserver;
    vi.doUnmock("three");
    vi.resetModules();
  });

  it("creates exactly one canvas and removes it on unmount", async () => {
    const { ParticleSphere } = await import("../components/sphere/ParticleSphere");
    const { unmount } = render(<ParticleSphere activity="idle" />);

    const stage = document.querySelector(".sphere-container");
    expect(stage?.querySelectorAll("canvas").length).toBe(1);

    unmount();

    // Asserted against the saved container, not the document: unmounting detaches the
    // whole subtree, so a document-wide query would report zero canvases whether or not
    // the cleanup ever ran - which is exactly how an earlier version of this test passed
    // with the removal deleted.
    expect(stage?.querySelectorAll("canvas").length).toBe(0);
    expect(disposed).toContain("renderer");
  });

  it("does not accumulate canvases across repeated open and close", async () => {
    /* Every mount owns its own canvas because a WebGL canvas cannot hand out a second
       context; if the old one stayed behind they would stack up on every open. */
    const { ParticleSphere } = await import("../components/sphere/ParticleSphere");
    const stages: Element[] = [];

    for (let i = 0; i < 3; i++) {
      const { unmount } = render(<ParticleSphere activity="thinking" />);
      const stage = document.querySelector(".sphere-container");
      expect(stage?.querySelectorAll("canvas").length).toBe(1);
      if (stage) stages.push(stage);
      unmount();
    }

    for (const stage of stages) {
      expect(stage.querySelectorAll("canvas").length).toBe(0);
    }
    expect(disposed.length).toBe(3);
  });

  it("builds nothing at all when switched off", async () => {
    /* The panel passes active={open}, so a closed dashboard must not hold a GL context
       or run an animation loop for a screen nobody is looking at. */
    const { ParticleSphere } = await import("../components/sphere/ParticleSphere");
    render(<ParticleSphere activity="idle" active={false} />);

    expect(document.querySelectorAll(".sphere-canvas").length).toBe(0);
  });
});

describe("activity profiles", () => {
  const states: MJActivity[] = ["offline", "idle", "thinking", "speaking"];

  it("gives every state its own look", () => {
    /* If two states shared a palette the sphere would stop being readable at a glance,
       which is the only reason it is on screen. */
    const palettes = states.map((state) => ACTIVITY_PROFILES[state].palette.join(","));

    expect(new Set(palettes).size).toBe(states.length);
  });

  it("makes offline the least active and thinking the most", () => {
    expect(ACTIVITY_PROFILES.offline.noiseIntensity).toBeLessThan(ACTIVITY_PROFILES.idle.noiseIntensity);
    expect(ACTIVITY_PROFILES.thinking.noiseIntensity).toBeGreaterThan(ACTIVITY_PROFILES.idle.noiseIntensity);
    expect(ACTIVITY_PROFILES.offline.opacity).toBeLessThan(ACTIVITY_PROFILES.idle.opacity);
  });

  it("makes speaking pulse faster than thinking", () => {
    /* Speaking is the state tied to output arriving, so its rhythm is the fastest thing
       on screen; thinking churns instead. */
    expect(ACTIVITY_PROFILES.speaking.pulseSpeed).toBeGreaterThan(ACTIVITY_PROFILES.thinking.pulseSpeed);
  });

  it("interpolates between profiles rather than snapping", () => {
    const mid = lerpProfile(ACTIVITY_PROFILES.idle, ACTIVITY_PROFILES.thinking, 0.5);

    expect(mid.noiseIntensity).toBeGreaterThan(ACTIVITY_PROFILES.idle.noiseIntensity);
    expect(mid.noiseIntensity).toBeLessThan(ACTIVITY_PROFILES.thinking.noiseIntensity);
  });

  it("ends a transition exactly on the target profile", () => {
    const done = lerpProfile(ACTIVITY_PROFILES.idle, ACTIVITY_PROFILES.speaking, 1);

    expect(done.noiseIntensity).toBeCloseTo(ACTIVITY_PROFILES.speaking.noiseIntensity);
    expect(done.label).toBe("SPEAKING");
  });
});
