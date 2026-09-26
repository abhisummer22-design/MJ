import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, act, fireEvent, waitFor } from "@testing-library/react";
import { DashboardPanel } from "../components/dashboard/DashboardPanel";
import { OrbStyleSwitch } from "../components/mj/OrbStyleSwitch";
import { dormantFor, phaseFor } from "../components/mj/phaseFor";
import { useChatStore } from "../state/chatStore";
import {
  DEFAULT_ORB_STYLE,
  ORB_STYLE_STORAGE_KEY,
  useDashboardOrbStore,
} from "../state/dashboardOrbStore";
import type { MJActivity } from "../components/sphere/activityProfiles";

/**
 * The real orb engine draws on a 2D canvas and needs ResizeObserver, neither of which jsdom has,
 * so it is replaced here by a stand-in that records what the dashboard hands it. What is pinned
 * is the dashboard's side of the contract: which orb is shown, what state it is given, and that
 * a failing orb cannot take the screen down. The engine itself was exercised in a real browser.
 */
const orb = vi.hoisted(() => ({ mounted: 0, unmounted: 0, fail: false }));

vi.mock("../components/mj/MJVoiceCore", async () => {
  const React = await import("react");
  const Stub = (props: { state?: string; dormant?: boolean; options?: unknown }) => {
    React.useEffect(() => {
      orb.mounted += 1;
      return () => {
        orb.unmounted += 1;
      };
    }, []);
    if (orb.fail) throw new Error("orb exploded");
    return React.createElement("div", {
      "data-testid": "mjvc-stub",
      "data-state": props.state,
      "data-dormant": String(props.dormant),
      "data-options": JSON.stringify(props.options),
    });
  };
  return { default: Stub };
});

const ENGINE_PHASES = ["idle", "listening", "thinking", "speaking"];

describe("phaseFor", () => {
  it("maps what MJ is doing onto the orb's phases", () => {
    expect(phaseFor("speaking", null)).toBe("speaking");
    expect(phaseFor("thinking", null)).toBe("thinking");
    expect(phaseFor("idle", "listening")).toBe("listening");
    expect(phaseFor("idle", null)).toBe("idle");
  });

  it("puts speaking ahead of thinking ahead of listening, like the dashboard's own activity", () => {
    expect(phaseFor("speaking", "listening")).toBe("speaking");
    expect(phaseFor("thinking", "listening")).toBe("thinking");
  });

  it("shows idle when offline, whatever the voice status claims", () => {
    expect(phaseFor("offline", "listening")).toBe("idle");
    expect(phaseFor("offline", "speaking")).toBe("idle");
  });

  it("only ever returns a phase the engine accepts, since it throws on anything else", () => {
    const activities: MJActivity[] = ["offline", "idle", "thinking", "speaking"];
    const statuses = [null, "idle", "connecting", "listening", "speaking", "processing", "error", "unexpected"];

    for (const activity of activities) {
      for (const status of statuses) {
        expect(ENGINE_PHASES).toContain(phaseFor(activity, status));
      }
    }
  });
});

describe("dormantFor", () => {
  const aiUp = { ai_configured: true, ai_reachable: true };

  it("is dormant when the engine is unreachable, whatever the AI says", () => {
    expect(dormantFor("offline", aiUp)).toBe(true);
    expect(dormantFor("offline", null)).toBe(true);
  });

  it("is dormant when the engine is up but no AI is reachable, as the header's AI badge reads", () => {
    expect(dormantFor("idle", { ai_configured: true, ai_reachable: false })).toBe(true);
    expect(dormantFor("idle", { ai_configured: false, ai_reachable: false })).toBe(true);
    expect(dormantFor("idle", { ai_configured: true })).toBe(true);
    expect(dormantFor("idle", null)).toBe(true);
  });

  it("is awake when the engine is up and an AI is reachable", () => {
    const activities: MJActivity[] = ["idle", "thinking", "speaking"];
    for (const activity of activities) {
      expect(dormantFor(activity, aiUp)).toBe(false);
    }
  });
});

describe("OrbStyleSwitch", () => {
  beforeEach(() => {
    localStorage.clear();
    useDashboardOrbStore.setState({ style: DEFAULT_ORB_STYLE });
  });

  it("offers both orbs, with the classic one selected by default", () => {
    render(<OrbStyleSwitch />);

    expect(screen.getByTestId("orb-style-classic")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("orb-style-voice-core")).toHaveAttribute("aria-pressed", "false");
  });

  it("switches and remembers the choice", () => {
    render(<OrbStyleSwitch />);

    fireEvent.click(screen.getByTestId("orb-style-voice-core"));

    expect(screen.getByTestId("orb-style-voice-core")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("orb-style-classic")).toHaveAttribute("aria-pressed", "false");
    expect(localStorage.getItem(ORB_STYLE_STORAGE_KEY)).toBe("voice-core");
  });
});

describe("dashboard orb switching", () => {
  beforeEach(() => {
    localStorage.clear();
    orb.mounted = 0;
    orb.unmounted = 0;
    orb.fail = false;
    useDashboardOrbStore.setState({ style: DEFAULT_ORB_STYLE });
    act(() => {
      useChatStore.setState({
        connectionStatus: "CONNECTED",
        isStreaming: false,
        isLoading: false,
        activeAgentTask: null,
        voiceStatus: null,
        messages: [],
        pendingConfirmations: [],
        lastError: null,
        backendInfo: null,
      });
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows the classic sphere and never loads the orb until it is chosen", () => {
    render(<DashboardPanel />);

    expect(document.querySelector(".sphere-container")).not.toBeNull();
    expect(screen.queryByTestId("voice-core-host")).toBeNull();
    expect(orb.mounted).toBe(0);
  });

  it("puts the voice-core orb in the sphere's place, without the controls that would compete with MJ's own", async () => {
    render(<DashboardPanel />);

    fireEvent.click(screen.getByTestId("orb-style-voice-core"));

    const stub = await screen.findByTestId("mjvc-stub");
    expect(screen.getByTestId("voice-core-host")).toBeInTheDocument();
    expect(stub).toHaveAttribute("data-state", "idle");
    expect(JSON.parse(stub.getAttribute("data-options") ?? "{}")).toMatchObject({ controls: false });
    // Nothing of the classic sphere is left running underneath it.
    expect(document.querySelector(".sphere-container")).toBeNull();
  });

  it("tells the stage which orb it shows, so the state pill can move clear of the voice-core orb", async () => {
    render(<DashboardPanel />);
    const stage = screen.getByTestId("dashboard-stage");
    expect(stage).toHaveAttribute("data-orb-style", "classic");

    fireEvent.click(screen.getByTestId("orb-style-voice-core"));
    await screen.findByTestId("mjvc-stub");
    expect(stage).toHaveAttribute("data-orb-style", "voice-core");

    fireEvent.click(screen.getByTestId("orb-style-classic"));
    expect(stage).toHaveAttribute("data-orb-style", "classic");
  });

  it("gives the orb the state MJ is really in", async () => {
    useDashboardOrbStore.setState({ style: "voice-core" });
    render(<DashboardPanel />);
    const stub = await screen.findByTestId("mjvc-stub");

    act(() => useChatStore.setState({ isStreaming: true }));
    expect(stub).toHaveAttribute("data-state", "speaking");

    act(() => useChatStore.setState({ isStreaming: false, isLoading: true }));
    expect(stub).toHaveAttribute("data-state", "thinking");

    act(() => useChatStore.setState({ isLoading: false, voiceStatus: "listening" }));
    expect(stub).toHaveAttribute("data-state", "listening");
  });

  it("lets the orb stand when MJ is available, and rest as scattered particles when the engine is unreachable", async () => {
    useDashboardOrbStore.setState({ style: "voice-core" });
    act(() =>
      useChatStore.setState({
        backendInfo: { service: "mj-engine", environment: "test", status: "ok", ai_configured: true, ai_reachable: true },
      }),
    );
    render(<DashboardPanel />);
    const stub = await screen.findByTestId("mjvc-stub");
    expect(stub).toHaveAttribute("data-dormant", "false");
    expect(screen.getByTestId("voice-core-host")).toHaveAttribute("data-dormant", "false");

    act(() => useChatStore.setState({ connectionStatus: "DISCONNECTED" }));

    expect(stub).toHaveAttribute("data-dormant", "true");
    expect(screen.getByTestId("voice-core-host")).toHaveAttribute("data-dormant", "true");
    // Offline is a look of the idle phase, not a phase of its own.
    expect(stub).toHaveAttribute("data-state", "idle");
  });

  it("also rests the orb when the engine is up but the AI is offline", async () => {
    useDashboardOrbStore.setState({ style: "voice-core" });
    act(() =>
      useChatStore.setState({
        backendInfo: { service: "mj-engine", environment: "test", status: "ok", ai_configured: true, ai_reachable: false },
      }),
    );
    render(<DashboardPanel />);

    const stub = await screen.findByTestId("mjvc-stub");

    expect(stub).toHaveAttribute("data-dormant", "true");
    expect(stub).toHaveAttribute("data-state", "idle");
  });

  it("keeps showing what MJ is doing, whether or not it is dormant", async () => {
    useDashboardOrbStore.setState({ style: "voice-core" });
    act(() =>
      useChatStore.setState({
        backendInfo: { service: "mj-engine", environment: "test", status: "ok", ai_configured: true, ai_reachable: false },
      }),
    );
    render(<DashboardPanel />);
    const stub = await screen.findByTestId("mjvc-stub");

    act(() => useChatStore.setState({ isStreaming: true }));

    expect(stub).toHaveAttribute("data-state", "speaking");
  });

  it("shuts the orb down when switching back to the classic sphere", async () => {
    useDashboardOrbStore.setState({ style: "voice-core" });
    render(<DashboardPanel />);
    await screen.findByTestId("mjvc-stub");

    fireEvent.click(screen.getByTestId("orb-style-classic"));

    await waitFor(() => expect(orb.unmounted).toBe(1));
    expect(screen.queryByTestId("voice-core-host")).toBeNull();
    expect(document.querySelector(".sphere-container")).not.toBeNull();
  });

  it("opens on the orb that was chosen last time", async () => {
    useDashboardOrbStore.setState({ style: "voice-core" });

    render(<DashboardPanel />);

    expect(await screen.findByTestId("mjvc-stub")).toBeInTheDocument();
    expect(screen.getByTestId("orb-style-voice-core")).toHaveAttribute("aria-pressed", "true");
  });

  it("keeps the dashboard usable, and lets you switch back, when the orb fails to start", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    orb.fail = true;
    useDashboardOrbStore.setState({ style: "voice-core" });

    render(<DashboardPanel />);

    expect(await screen.findByText("Voice core unavailable")).toBeInTheDocument();
    // The readouts are the part that carries the truth, and they are still there.
    expect(screen.getByText("STATE")).toBeInTheDocument();
    expect(screen.getAllByText("IDLE").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByTestId("orb-style-classic"));

    expect(screen.queryByText("Voice core unavailable")).toBeNull();
    expect(document.querySelector(".sphere-container")).not.toBeNull();
  });
});
