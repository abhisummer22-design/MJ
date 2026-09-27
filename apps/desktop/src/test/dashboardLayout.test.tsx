import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, act, fireEvent } from "@testing-library/react";
import { App } from "../App";
import { DashboardPanel } from "../components/dashboard/DashboardPanel";
import { useChatStore } from "../state/chatStore";
import { STORAGE_KEY, DEFAULT_CHAT_WIDTH, CHAT_MIN_WIDTH } from "../hooks/useDashboardResize";

vi.mock("../hooks/useWebSocket", () => ({
  useWebSocket: () => ({
    sendStreamingMessage: vi.fn(),
    interrupt: vi.fn(),
    isStreaming: false,
    isLoading: false,
  }),
}));

vi.mock("../hooks/useBackendStatus", () => ({
  useBackendStatus: () => ({
    connectionStatus: "CONNECTED",
    backendInfo: null,
    lastError: null,
    checkStatus: vi.fn(),
  }),
}));

vi.mock("../hooks/useWakeWord", () => ({ useWakeWord: () => ({ listening: false }) }));

describe("Dashboard 3-Column Layout with Resizable Handle", () => {
  beforeEach(() => {
    localStorage.clear();
    act(() => {
      useChatStore.setState({
        messages: [],
        pendingConfirmations: [],
        lastError: null,
        isStreaming: false,
        backendInfo: null,
      });
    });
  });

  it("renders 4 elements in order: Chat, Resizer Handle, Orb Stage, Readouts", () => {
    const { container } = render(
      <DashboardPanel chatInput={<div data-testid="test-input">input</div>}>
        <div data-testid="test-chat">chat content</div>
      </DashboardPanel>,
    );

    const body = container.querySelector(".dashboard-body");
    expect(body).not.toBeNull();
    const children = Array.from(body!.children);
    expect(children.length).toBe(4);

    // 1. Chat column (Left)
    expect(children[0]).toHaveClass("dashboard-chat-column");
    expect(children[0].querySelector("[data-testid='test-chat']")).not.toBeNull();
    expect(children[0].querySelector("[data-testid='test-input']")).not.toBeNull();

    // 2. Resize handle (Boundary)
    expect(children[1]).toHaveClass("dashboard-resize-handle");
    expect(children[1].getAttribute("role")).toBe("separator");
    expect(children[1].getAttribute("aria-orientation")).toBe("vertical");

    // 3. Orb Stage (Center)
    expect(children[2]).toHaveClass("dashboard-stage");
    expect(children[2].getAttribute("data-testid")).toBe("dashboard-stage");

    // 4. Readouts sidebar (Right)
    expect(children[3]).toHaveClass("dashboard-readouts");
    expect(children[3].querySelector(".dashboard-card-title")?.textContent).toBe("STATE");
  });

  it("docks chatInput at the bottom of the left column", () => {
    const { container } = render(
      <DashboardPanel chatInput={<input data-testid="docked-composer" placeholder="Write..." />}>
        <div>Messages list</div>
      </DashboardPanel>,
    );

    const chatCol = container.querySelector(".dashboard-chat-column");
    expect(chatCol).not.toBeNull();

    const inputWrapper = chatCol?.querySelector(".dashboard-chat-input-wrapper");
    expect(inputWrapper).not.toBeNull();
    expect(inputWrapper?.querySelector("[data-testid='docked-composer']")).not.toBeNull();
  });

  it("houses STATE, WORK, MEMORY, and TIMELINE strictly inside the right readouts sidebar", () => {
    const { container } = render(<DashboardPanel />);

    const readouts = container.querySelector(".dashboard-readouts");
    expect(readouts).not.toBeNull();

    const titles = Array.from(readouts!.querySelectorAll(".dashboard-card-title")).map(
      (el) => el.textContent?.trim(),
    );

    expect(titles).toContain("STATE");
    expect(titles).toContain("WORK");
    expect(titles).toContain("MEMORY");
    expect(titles).toContain("TIMELINE");
  });

  it("supports keyboard resizing via ArrowLeft and ArrowRight keys with ARIA updates", () => {
    const { container } = render(<DashboardPanel />);

    const handle = container.querySelector(".dashboard-resize-handle") as HTMLElement;
    expect(handle).not.toBeNull();
    expect(handle.getAttribute("tabindex")).toBe("0");

    const initialVal = parseInt(handle.getAttribute("aria-valuenow") || "0", 10);
    expect(initialVal).toBe(DEFAULT_CHAT_WIDTH);

    // Increase width with ArrowRight
    act(() => {
      fireEvent.keyDown(handle, { key: "ArrowRight" });
    });
    const afterRight = parseInt(handle.getAttribute("aria-valuenow") || "0", 10);
    expect(afterRight).toBe(initialVal + 16);

    // Decrease width with ArrowLeft
    act(() => {
      fireEvent.keyDown(handle, { key: "ArrowLeft" });
    });
    const afterLeft = parseInt(handle.getAttribute("aria-valuenow") || "0", 10);
    expect(afterLeft).toBe(initialVal);

    // Larger adjustment with Shift + ArrowRight
    act(() => {
      fireEvent.keyDown(handle, { key: "ArrowRight", shiftKey: true });
    });
    const afterShiftRight = parseInt(handle.getAttribute("aria-valuenow") || "0", 10);
    expect(afterShiftRight).toBe(initialVal + 48);

    // Minimum clamping at CHAT_MIN_WIDTH (320px)
    for (let i = 0; i < 20; i++) {
      act(() => {
        fireEvent.keyDown(handle, { key: "ArrowLeft", shiftKey: true });
      });
    }
    const atMin = parseInt(handle.getAttribute("aria-valuenow") || "0", 10);
    expect(atMin).toBe(CHAT_MIN_WIDTH);
  });

  it("persists resized width to localStorage and restores on mount", () => {
    localStorage.setItem(STORAGE_KEY, "450");

    const { container } = render(<DashboardPanel />);
    const handle = container.querySelector(".dashboard-resize-handle");
    expect(handle?.getAttribute("aria-valuenow")).toBe("450");

    // Resizing updates localStorage
    act(() => {
      fireEvent.keyDown(handle!, { key: "ArrowRight" });
    });
    expect(localStorage.getItem(STORAGE_KEY)).toBe("466");
  });

  it("mounts full App with docked composer and resizer between chat and orb", () => {
    const { container } = render(<App />);

    // AppShell footer is not rendered
    expect(container.querySelector(".app-footer")).toBeNull();

    // Input bar is present inside dashboard-chat-column
    const chatCol = container.querySelector(".dashboard-chat-column");
    expect(chatCol).not.toBeNull();
    expect(chatCol?.querySelector(".chat-input")).not.toBeNull();
    expect(screen.getByPlaceholderText(/type a message/i)).toBeInTheDocument();

    // Resize handle is between chat and stage
    const handle = container.querySelector(".dashboard-resize-handle");
    expect(handle).not.toBeNull();
    expect(chatCol?.nextElementSibling).toBe(handle);

    const stage = container.querySelector(".dashboard-stage");
    expect(stage).not.toBeNull();
    expect(handle?.nextElementSibling).toBe(stage);
  });

  it("positions resize handle at Chat-Orb boundary with separator semantics and clean Orb center", () => {
    const { container } = render(<DashboardPanel />);

    const handle = container.querySelector(".dashboard-resize-handle");
    expect(handle).not.toBeNull();
    expect(handle).toHaveAttribute("role", "separator");
    expect(handle).toHaveAttribute("aria-orientation", "vertical");
    expect(handle).toHaveAttribute("data-testid", "dashboard-resize-handle");

    // Clean Orb center: no circular grip, arrow icon, or tooltip sitting inside handle over the Orb
    const arrowsSvg = handle?.querySelector(".resize-handle-arrows");
    expect(arrowsSvg).toBeNull();
    const grip = handle?.querySelector(".resize-handle-grip");
    expect(grip).toBeNull();
    expect(handle?.getAttribute("title")).toBeNull();

    const stage = container.querySelector(".dashboard-stage");
    expect(stage).not.toBeNull();
    expect(stage).toHaveAttribute("data-testid", "dashboard-stage");
  });

  it("collapses and re-expands the readouts panel from its own toggle, keeping MemorySnippetsCard mounted", () => {
    const { container } = render(<DashboardPanel />);

    const toggle = screen.getByTestId("dashboard-readouts-toggle");
    const readouts = container.querySelector(".dashboard-readouts");
    const content = container.querySelector("#dashboard-readouts-content");
    expect(readouts).toHaveAttribute("data-collapsed", "false");
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(content).not.toHaveAttribute("hidden");
    expect(screen.getByText("STATE")).toBeInTheDocument();

    act(() => {
      fireEvent.click(toggle);
    });
    expect(readouts).toHaveAttribute("data-collapsed", "true");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(content).toHaveAttribute("hidden");
    // Collapsed via `hidden`, not unmounted: the toggle button itself stays outside the hidden wrapper.
    expect(container.querySelector(".dashboard-readouts-toggle")).not.toBeNull();

    act(() => {
      fireEvent.click(toggle);
    });
    expect(readouts).toHaveAttribute("data-collapsed", "false");
    expect(content).not.toHaveAttribute("hidden");
    expect(screen.getByText("STATE")).toBeInTheDocument();
  });

  it("contains strictly only the main Orb in center stage with no secondary ring visualizations", () => {
    const { container } = render(<DashboardPanel />);

    const stage = container.querySelector(".dashboard-stage");
    expect(stage).not.toBeNull();

    // Verify secondary decorative ring container and arcs are completely absent
    expect(container.querySelector(".dashboard-ring")).toBeNull();
    expect(container.querySelector(".dashboard-ring-arc")).toBeNull();
    expect(container.querySelector(".dashboard-ring-arc-outer")).toBeNull();
    expect(container.querySelector(".dashboard-ring-arc-inner")).toBeNull();

    // Stage contains no ring elements
    const ringElements = stage?.querySelectorAll('[class*="ring"]');
    expect(ringElements?.length ?? 0).toBe(0);
  });
});
