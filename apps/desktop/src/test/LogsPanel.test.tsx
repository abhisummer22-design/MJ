import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { LogsPanel } from "../components/logviewer/LogsPanel";
import { api } from "../services/api";

const sampleResponse = (lines: string[]) => ({
  path: "logs/session.log",
  exists: true,
  lines,
  returned: lines.length,
  filtered: false,
});

describe("LogsPanel Component", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("renders nothing when closed", () => {
    const spy = vi.spyOn(api, "getSessionLogs");
    const { container } = render(<LogsPanel open={false} onClose={vi.fn()} />);

    expect(container.firstChild).toBeNull();
    expect(spy).not.toHaveBeenCalled();
  });

  it("loads and shows log lines when opened", async () => {
    vi.spyOn(api, "getSessionLogs").mockResolvedValue(
      sampleResponse(["2026-09-06 | event=VOICE_USER_SPEECH | text='hello'"])
    );

    render(<LogsPanel open={true} onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText(/VOICE_USER_SPEECH/)).toBeDefined();
    });
  });

  it("passes the typed filter through to the API", async () => {
    const spy = vi.spyOn(api, "getSessionLogs").mockResolvedValue(sampleResponse([]));

    render(<LogsPanel open={true} onClose={vi.fn()} />);
    await waitFor(() => expect(spy).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText("Filter log lines"), { target: { value: "TOOL_CALL" } });

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(300, "TOOL_CALL");
    });
  });

  it("applies a quick-filter chip", async () => {
    const spy = vi.spyOn(api, "getSessionLogs").mockResolvedValue(sampleResponse([]));

    render(<LogsPanel open={true} onClose={vi.fn()} />);
    await waitFor(() => expect(spy).toHaveBeenCalled());

    fireEvent.click(screen.getByText("Errors"));

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(300, "ERROR,FAILED");
    });
  });

  it("shows an error message instead of crashing when the log cannot be read", async () => {
    vi.spyOn(api, "getSessionLogs").mockRejectedValue(new Error("Backend offline."));

    render(<LogsPanel open={true} onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("Backend offline.")).toBeDefined();
    });
  });

  it("stops polling once closed", async () => {
    vi.useFakeTimers();
    const spy = vi.spyOn(api, "getSessionLogs").mockResolvedValue(sampleResponse([]));

    const { rerender } = render(<LogsPanel open={true} onClose={vi.fn()} />);
    const callsWhileOpen = spy.mock.calls.length;

    rerender(<LogsPanel open={false} onClose={vi.fn()} />);
    vi.advanceTimersByTime(10000);

    expect(spy.mock.calls.length).toBe(callsWhileOpen);
  });
});
