import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { SuggestionsStrip } from "../components/proactive/SuggestionsStrip";
import { api } from "../services/api";
import type { Suggestion, SuggestionsResponse } from "../types/api";

const resumable: Suggestion = {
  id: "task:t1",
  kind: "resumable_task",
  title: "Unfinished task",
  detail: '"notepad kholo aur volume 30 kar do" stopped after 1 of 2 steps.',
  severity: "info",
  action: "resume_task",
  action_target: "t1",
};

const diskWarning: Suggestion = {
  id: "disk:C:",
  kind: "system_health",
  title: "C: is nearly full",
  detail: "96% used, 4.0 GB free.",
  severity: "warning",
  action: "none",
  action_target: null,
};

const response = (overrides: Partial<SuggestionsResponse> = {}): SuggestionsResponse => ({
  enabled: true,
  suggestions: [resumable],
  ...overrides,
});

describe("SuggestionsStrip", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders nothing when the user has not opted in", async () => {
    vi.spyOn(api, "getSuggestions").mockResolvedValue(response({ enabled: false, suggestions: [resumable] }));

    const { container } = render(<SuggestionsStrip />);

    await waitFor(() => expect(api.getSuggestions).toHaveBeenCalled());
    expect(container.firstChild).toBeNull();
  });

  it("renders nothing when there is nothing to say", async () => {
    vi.spyOn(api, "getSuggestions").mockResolvedValue(response({ suggestions: [] }));

    const { container } = render(<SuggestionsStrip />);

    await waitFor(() => expect(api.getSuggestions).toHaveBeenCalled());
    expect(container.firstChild).toBeNull();
  });

  it("shows a suggestion with its detail", async () => {
    vi.spyOn(api, "getSuggestions").mockResolvedValue(response({ suggestions: [diskWarning] }));

    render(<SuggestionsStrip />);

    await waitFor(() => expect(screen.getByText("C: is nearly full")).toBeDefined());
    expect(screen.getByText("96% used, 4.0 GB free.")).toBeDefined();
  });

  it("does not act on its own - resuming happens only when the user clicks", async () => {
    vi.spyOn(api, "getSuggestions").mockResolvedValue(response());
    const resumeSpy = vi.spyOn(api, "resumeTask").mockResolvedValue({
      task_id: "t1",
      status: "COMPLETED",
      summary: "done",
    });

    render(<SuggestionsStrip />);
    await waitFor(() => expect(screen.getByText("Unfinished task")).toBeDefined());

    expect(resumeSpy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByText("Resume"));

    await waitFor(() => expect(resumeSpy).toHaveBeenCalledWith("t1"));
  });

  it("offers no action button for an informational suggestion", async () => {
    vi.spyOn(api, "getSuggestions").mockResolvedValue(response({ suggestions: [diskWarning] }));

    render(<SuggestionsStrip />);

    await waitFor(() => expect(screen.getByText("C: is nearly full")).toBeDefined());
    expect(screen.queryByText("Resume")).toBeNull();
  });

  it("dismisses a suggestion locally", async () => {
    vi.spyOn(api, "getSuggestions").mockResolvedValue(response({ suggestions: [diskWarning] }));

    render(<SuggestionsStrip />);
    await waitFor(() => expect(screen.getByText("C: is nearly full")).toBeDefined());

    fireEvent.click(screen.getByLabelText("Dismiss: C: is nearly full"));

    await waitFor(() => expect(screen.queryByText("C: is nearly full")).toBeNull());
  });

  it("tells the user when a resume fails instead of looking untouched", async () => {
    vi.spyOn(api, "getSuggestions").mockResolvedValue(response());
    vi.spyOn(api, "resumeTask").mockRejectedValue(new Error("Task could not be read."));

    render(<SuggestionsStrip />);
    await waitFor(() => expect(screen.getByText("Unfinished task")).toBeDefined());

    fireEvent.click(screen.getByText("Resume"));

    await waitFor(() => expect(screen.getByText("Task could not be read.")).toBeDefined());
    // The suggestion stays, so the user can try again once the cause is fixed.
    expect(screen.getByText("Unfinished task")).toBeDefined();
  });

  it("stays silent when the endpoint fails", async () => {
    vi.spyOn(api, "getSuggestions").mockRejectedValue(new Error("Backend offline"));

    const { container } = render(<SuggestionsStrip />);

    await waitFor(() => expect(api.getSuggestions).toHaveBeenCalled());
    expect(container.firstChild).toBeNull();
  });
});
