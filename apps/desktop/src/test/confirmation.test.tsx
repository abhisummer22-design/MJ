import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { ConfirmationModal } from "../components/confirmation/ConfirmationModal";
import { useChatStore } from "../state/chatStore";
import { ApiError, api } from "../services/api";
import type { ConfirmationItem } from "../types/api";

const mockConfirmation: ConfirmationItem = {
  confirmation_id: "conf-12345",
  task_id: "task-999",
  step_id: "step-1",
  tool_name: "system.create_folder",
  risk_level: "HIGH",
  title: "Create folder 'MJ' in root directory",
  description: "Creating a folder in the root path requires explicit approval.",
  target: "C:\\MJ",
  arguments_summary: {
    path: "C:\\MJ",
    overwrite: false,
  },
  status: "PENDING",
  created_at: new Date().toISOString(),
};

describe("ConfirmationModal Component", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useChatStore.getState().setPendingConfirmations([]);
  });

  it("does not render when confirmations list is empty", () => {
    const { container } = render(<ConfirmationModal confirmations={[]} />);
    expect(container.firstChild).toBeNull();
  });

  it("renders confirmation details accurately", () => {
    render(<ConfirmationModal confirmations={[mockConfirmation]} />);

    expect(screen.getByText("Create folder 'MJ' in root directory")).toBeDefined();
    expect(screen.getByText("HIGH RISK")).toBeDefined();
    expect(screen.getByText("system.create_folder")).toBeDefined();
    expect(screen.getByText(/Target: C:\\MJ/)).toBeDefined();
    expect(screen.getByText("Creating a folder in the root path requires explicit approval.")).toBeDefined();
    expect(screen.getByText("Approve & Execute")).toBeDefined();
    expect(screen.getByText("Reject Action")).toBeDefined();
  });

  it("calls api.approveConfirmation and removes confirmation on approval", async () => {
    const approveSpy = vi.spyOn(api, "approveConfirmation").mockResolvedValue({
      ...mockConfirmation,
      status: "APPROVED",
    });

    useChatStore.getState().setPendingConfirmations([mockConfirmation]);

    render(<ConfirmationModal confirmations={[mockConfirmation]} />);

    const approveBtn = screen.getByText("Approve & Execute");
    fireEvent.click(approveBtn);

    await waitFor(() => {
      expect(approveSpy).toHaveBeenCalledWith("conf-12345");
      expect(useChatStore.getState().pendingConfirmations).toHaveLength(0);
    });
  });

  it("calls api.rejectConfirmation and removes confirmation on rejection", async () => {
    const rejectSpy = vi.spyOn(api, "rejectConfirmation").mockResolvedValue({
      ...mockConfirmation,
      status: "REJECTED",
    });

    useChatStore.getState().setPendingConfirmations([mockConfirmation]);

    render(<ConfirmationModal confirmations={[mockConfirmation]} />);

    const rejectBtn = screen.getByText("Reject Action");
    fireEvent.click(rejectBtn);

    await waitFor(() => {
      expect(rejectSpy).toHaveBeenCalledWith("conf-12345");
      expect(useChatStore.getState().pendingConfirmations).toHaveLength(0);
    });
  });

  it("displays error message if approval fails", async () => {
    vi.spyOn(api, "approveConfirmation").mockRejectedValue(new Error("Network timeout during authorization"));

    render(<ConfirmationModal confirmations={[mockConfirmation]} />);

    const approveBtn = screen.getByText("Approve & Execute");
    fireEvent.click(approveBtn);

    await waitFor(() => {
      expect(screen.getByText("Network timeout during authorization")).toBeDefined();
    });
  });

  it("lets go of a question the engine says ran out of time, instead of leaving a window nothing can close", async () => {
    vi.spyOn(api, "approveConfirmation").mockRejectedValue(
      new ApiError("Confirmation 'conf-12345' has expired and cannot be approved.", 400)
    );
    useChatStore.getState().setPendingConfirmations([mockConfirmation]);
    render(<ConfirmationModal confirmations={[mockConfirmation]} />);

    fireEvent.click(screen.getByText("Approve & Execute"));

    await waitFor(() => {
      expect(useChatStore.getState().pendingConfirmations).toHaveLength(0);
    });
    expect(screen.queryByText(/has expired/)).toBeNull();
  });

  it("lets go of a question the engine does not know any more when it is rejected", async () => {
    vi.spyOn(api, "rejectConfirmation").mockRejectedValue(new ApiError("Confirmation 'conf-12345' not found.", 404));
    useChatStore.getState().setPendingConfirmations([mockConfirmation]);
    render(<ConfirmationModal confirmations={[mockConfirmation]} />);

    fireEvent.click(screen.getByText("Reject Action"));

    await waitFor(() => {
      expect(useChatStore.getState().pendingConfirmations).toHaveLength(0);
    });
  });

  it("keeps the window open with the error for a failure that may pass on a second try", async () => {
    vi.spyOn(api, "approveConfirmation").mockRejectedValue(new ApiError("Engine starting", 503));
    useChatStore.getState().setPendingConfirmations([mockConfirmation]);
    render(<ConfirmationModal confirmations={[mockConfirmation]} />);

    fireEvent.click(screen.getByText("Approve & Execute"));

    await waitFor(() => {
      expect(screen.getByText("Engine starting")).toBeDefined();
    });
    expect(useChatStore.getState().pendingConfirmations).toHaveLength(1);
  });
});
