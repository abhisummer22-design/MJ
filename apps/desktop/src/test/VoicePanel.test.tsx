import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { VoicePanel } from "../components/voice/VoicePanel";

describe("VoicePanel Component", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders nothing when closed", () => {
    const { container } = render(<VoicePanel open={false} onClose={vi.fn()} />);
    expect(container.firstChild).toBeNull();
  });

  it("requests the microphone when opened", async () => {
    const getUserMedia = vi.fn().mockRejectedValue(new DOMException("no mic", "NotFoundError"));
    vi.stubGlobal("navigator", { ...navigator, mediaDevices: { getUserMedia } });

    render(<VoicePanel open={true} onClose={vi.fn()} />);

    await waitFor(() => expect(getUserMedia).toHaveBeenCalledTimes(1));
  });

  it("shows an error instead of crashing when the microphone is unavailable", async () => {
    vi.stubGlobal("navigator", {
      ...navigator,
      mediaDevices: { getUserMedia: vi.fn().mockRejectedValue(new DOMException("no mic", "NotFoundError")) },
    });

    render(<VoicePanel open={true} onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText(/no mic/i)).toBeDefined();
    });
    expect(screen.getByText("Idle")).toBeDefined();
  });

  it("calls onClose when End Conversation is clicked", async () => {
    vi.stubGlobal("navigator", {
      ...navigator,
      mediaDevices: { getUserMedia: vi.fn().mockRejectedValue(new DOMException("no mic", "NotFoundError")) },
    });
    const onClose = vi.fn();

    render(<VoicePanel open={true} onClose={onClose} />);
    await waitFor(() => screen.getByText("Idle"));

    fireEvent.click(screen.getByText("End Conversation"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
