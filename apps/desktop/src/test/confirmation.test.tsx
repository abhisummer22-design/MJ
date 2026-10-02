import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { ConfirmationModal, errorForQuestion } from "../components/confirmation/ConfirmationModal";
import { ChatArea } from "../components/chat/ChatArea";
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

/** The next question behind the first one, in the shape the engine's own queue holds them. */
const nextQuestion: ConfirmationItem = {
  confirmation_id: "conf-67890",
  task_id: "task-1000",
  step_id: "step-1",
  tool_name: "system.delete_file",
  risk_level: "HIGH",
  title: "Delete report.txt",
  description: "Deleting a file needs explicit approval.",
  target: "report.txt",
  arguments_summary: { path: "report.txt" },
  status: "PENDING",
  created_at: new Date().toISOString(),
};

/**
 * What the engine sends when a fetch cannot reach it: the API client rewrites the browser's
 * "Failed to fetch" into this before anything downstream ever sees it (`api.ts:113-115`).
 */
const OFFLINE = `Backend offline. Make sure the MJ Engine is running on ${api.getBaseUrl()}`;

/** The modal as the app mounts it, over the transcript it is explaining itself in. */
function ModalOverChat({ confirmations }: { confirmations: ConfirmationItem[] }) {
  const messages = useChatStore((s) => s.messages);
  return (
    <>
      <ConfirmationModal confirmations={confirmations} />
      <ChatArea messages={messages} isLoading={false} />
    </>
  );
}

describe("ConfirmationModal Component", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useChatStore.getState().setPendingConfirmations([]);
    useChatStore.setState({ messages: [] });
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
    // The engine's own wording for this (confirmation/service.py:89), delivered through the error
    // body the app's exception handler builds for every HTTPException (main.py:218-236).
    vi.spyOn(api, "approveConfirmation").mockRejectedValue(
      new ApiError("Confirmation 'conf-12345' has expired and cannot be approved.", 400)
    );
    useChatStore.getState().setPendingConfirmations([mockConfirmation]);
    render(<ModalOverChat confirmations={[mockConfirmation]} />);

    fireEvent.click(screen.getByText("Approve & Execute"));

    await waitFor(() => {
      expect(useChatStore.getState().pendingConfirmations).toHaveLength(0);
    });
    // Letting the window go is right - nothing could close it - but the person who just tried to
    // approve is owed the reason, and the engine went out of its way to send it. Dropping it left
    // the approval silently ignored, which is what this assertion used to lock in.
    expect(screen.getByText(/has expired and cannot be approved/)).toBeDefined();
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

/**
 * `actionError` was component state keyed to nothing, so a failure belonged to whichever question
 * happened to be on screen when it was written. The user approved a folder creation while the engine
 * was unreachable, then moved on to a delete-file question, and was told they were offline about an
 * action they had not just taken.
 */
describe("a failure belongs to the question it happened on", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useChatStore.getState().setPendingConfirmations([]);
    useChatStore.setState({ messages: [] });
  });

  /** Shows the queue, fails the question on screen, and leaves the failure showing. */
  async function failTheFirstQuestion(queue: ConfirmationItem[], failure: string) {
    vi.spyOn(api, "approveConfirmation").mockRejectedValue(new Error(failure));
    const { rerender } = render(<ModalOverChat confirmations={queue} />);

    fireEvent.click(screen.getByText("Approve & Execute"));
    await waitFor(() => {
      expect(screen.getByText(failure)).toBeDefined();
    });

    return { rerender };
  }

  it("shows a failure against the question that produced it, and nothing else", () => {
    // The rule the dialog renders by, on its own: a failure is about one answer the person gave.
    // Asserted separately because the other tests here could not catch it - React runs the
    // clear-on-change before a rerender's assertions are read, so a failure carried onto the next
    // question for a single frame is invisible to them.
    const failure = { confirmationId: "conf-12345", message: OFFLINE };

    expect(errorForQuestion(failure, "conf-12345")).toBe(OFFLINE);
    expect(errorForQuestion(failure, "conf-67890")).toBeNull();
    expect(errorForQuestion(null, "conf-12345")).toBeNull();
    // Nothing on screen at all (the queue emptied) shows nothing rather than the last failure.
    expect(errorForQuestion(failure, null)).toBeNull();
  });

  it("still shows the failure on the question it happened to", async () => {
    await failTheFirstQuestion([mockConfirmation, nextQuestion], OFFLINE);

    expect(screen.getByText(OFFLINE)).toBeDefined();
  });

  it("does not carry it onto the question the queue moves on to", async () => {
    const { rerender } = await failTheFirstQuestion([mockConfirmation, nextQuestion], OFFLINE);

    // The engine resolved the first question, so the next one takes its place - the queue advancing
    // is a rerender of the same component, not a new one.
    rerender(<ModalOverChat confirmations={[nextQuestion]} />);

    expect(screen.getByText("Delete report.txt")).toBeDefined();
    expect(screen.queryByText(OFFLINE)).toBeNull();
  });

  it("does not bring it back when the queue cycles round to the same question", async () => {
    const { rerender } = await failTheFirstQuestion([mockConfirmation, nextQuestion], OFFLINE);

    rerender(<ModalOverChat confirmations={[nextQuestion]} />);
    rerender(<ModalOverChat confirmations={[mockConfirmation, nextQuestion]} />);

    // A stale failure keyed only by id would resurface here, saying the folder question failed when
    // it is on screen for the first time.
    expect(screen.getByText("Create folder 'MJ' in root directory")).toBeDefined();
    expect(screen.queryByText(OFFLINE)).toBeNull();
  });

  it("shows the failure on whichever question is answered, not only the first", async () => {
    const approve = vi.spyOn(api, "approveConfirmation").mockRejectedValue(new ApiError("Engine starting", 503));
    const { rerender } = render(<ModalOverChat confirmations={[mockConfirmation, nextQuestion]} />);

    // The first question is answered elsewhere, so approving now targets the second. This is the
    // direction the other tests would not catch: keying the error to the question could just as
    // easily have keyed it to the one that happened to be first.
    rerender(<ModalOverChat confirmations={[nextQuestion]} />);
    fireEvent.click(screen.getByText("Approve & Execute"));

    await waitFor(() => {
      expect(screen.getByText("Engine starting")).toBeDefined();
    });
    expect(approve).toHaveBeenCalledWith("conf-67890");
  });
});
