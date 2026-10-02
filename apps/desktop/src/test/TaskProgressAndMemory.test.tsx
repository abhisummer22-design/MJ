import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { TaskProgress } from "../components/task/TaskProgress";
import { MemoryPanel } from "../components/memory/MemoryPanel";
import { useChatStore } from "../state/chatStore";
import { api } from "../services/api";
import type { MemoryItem } from "../types/api";

const memory = (overrides: Partial<MemoryItem> = {}): MemoryItem => ({
  memory_id: "mem_1",
  category: "PREFERENCE",
  content: "Primary browser is Chrome.",
  importance: 0.9,
  source: "USER_EXPLICIT",
  status: "ACTIVE",
  created_at: "2026-09-07T10:00:00",
  updated_at: "2026-09-07T10:00:00",
  ...overrides,
});

describe("TaskProgress", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useChatStore.setState({ activeAgentTask: null });
  });

  it("shows nothing when no task is running", () => {
    const { container } = render(<TaskProgress />);
    expect(container.firstChild).toBeNull();
  });

  it("shows which step of how many is running", () => {
    useChatStore.setState({
      activeAgentTask: {
        status: "AGENT_STEP_STARTED",
        description: "Execute system.open_application",
        completedSteps: 1,
        totalSteps: 3,
      },
    });

    render(<TaskProgress />);

    expect(screen.getByText("step 2 of 3")).toBeDefined();
    expect(screen.getByText(/Execute system.open_application/)).toBeDefined();
  });

  it("labels the verification phase", () => {
    useChatStore.setState({
      activeAgentTask: { status: "VERIFYING", toolName: "system.open_application", totalSteps: 1 },
    });

    render(<TaskProgress />);

    expect(screen.getByText("Checking the result")).toBeDefined();
  });

  it("still renders when the engine sent no step counts", () => {
    useChatStore.setState({ activeAgentTask: { status: "AGENT_STARTED" } });

    render(<TaskProgress />);

    expect(screen.getByText("Working on it")).toBeDefined();
    expect(screen.queryByText(/step .* of/)).toBeNull();
  });

  // The card is only cleared when a terminal event arrives, and some paths never send one - a turn
  // stopped for confirmation, for instance. The card then outlives the work. It used to render those
  // as "Working on it", while the state panel beside it said there was no active task: one honest
  // indicator and one lying, about the same run.
  it.each(["AGENT_COMPLETED", "AGENT_ABORTED", "AGENT_FAILED", "AGENT_CANCELLED"])(
    "renders nothing for a run that ended with %s",
    (status) => {
      useChatStore.setState({ activeAgentTask: { taskId: "t1", status, description: "fetching the page" } });

      render(<TaskProgress />);

      expect(screen.queryByText("Working on it")).toBeNull();
      expect(screen.queryByText("fetching the page")).toBeNull();
    },
  );

  it("still shows progress for a run that is genuinely going", () => {
    useChatStore.setState({ activeAgentTask: { taskId: "t1", status: "TOOL_STARTED", toolName: "browser.open" } });

    render(<TaskProgress />);

    expect(screen.getByText("Running")).toBeDefined();
    expect(screen.getByText(/browser\.open/)).toBeDefined();
  });
});

describe("MemoryPanel", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders nothing when closed", () => {
    const spy = vi.spyOn(api, "getMemories");
    const { container } = render(<MemoryPanel open={false} onClose={vi.fn()} />);

    expect(container.firstChild).toBeNull();
    expect(spy).not.toHaveBeenCalled();
  });

  it("lists what MJ remembers", async () => {
    vi.spyOn(api, "getMemories").mockResolvedValue({ memories: [memory()], total: 1 });

    render(<MemoryPanel open={true} onClose={vi.fn()} />);

    await waitFor(() => expect(screen.getByText("Primary browser is Chrome.")).toBeDefined());
    expect(screen.getByText(/PREFERENCE/)).toBeDefined();
  });

  it("says so when nothing is remembered", async () => {
    vi.spyOn(api, "getMemories").mockResolvedValue({ memories: [], total: 0 });

    render(<MemoryPanel open={true} onClose={vi.fn()} />);

    await waitFor(() => expect(screen.getByText(/Nothing remembered yet/)).toBeDefined());
  });

  it("forgets a memory softly and drops it from the list", async () => {
    vi.spyOn(api, "getMemories").mockResolvedValue({ memories: [memory()], total: 1 });
    const forgetSpy = vi.spyOn(api, "forgetMemory").mockResolvedValue({ memory_id: "mem_1" });

    render(<MemoryPanel open={true} onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByText("Primary browser is Chrome.")).toBeDefined());

    fireEvent.click(screen.getByText("Forget"));

    await waitFor(() => expect(forgetSpy).toHaveBeenCalledWith("mem_1", false));
    await waitFor(() => expect(screen.queryByText("Primary browser is Chrome.")).toBeNull());
  });

  it("deletes permanently when asked", async () => {
    vi.spyOn(api, "getMemories").mockResolvedValue({ memories: [memory()], total: 1 });
    const forgetSpy = vi.spyOn(api, "forgetMemory").mockResolvedValue({ memory_id: "mem_1" });

    render(<MemoryPanel open={true} onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByText("Delete")).toBeDefined());

    fireEvent.click(screen.getByText("Delete"));

    await waitFor(() => expect(forgetSpy).toHaveBeenCalledWith("mem_1", true));
  });

  it("shows an error instead of an empty list when loading fails", async () => {
    vi.spyOn(api, "getMemories").mockRejectedValue(new Error("Backend offline"));

    render(<MemoryPanel open={true} onClose={vi.fn()} />);

    await waitFor(() => expect(screen.getByText("Backend offline")).toBeDefined());
  });
});
