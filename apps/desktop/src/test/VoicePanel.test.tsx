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
    expect(screen.getByText("Error")).toBeDefined();
  });

  it("calls onClose when End Conversation is clicked", async () => {
    vi.stubGlobal("navigator", {
      ...navigator,
      mediaDevices: { getUserMedia: vi.fn().mockRejectedValue(new DOMException("no mic", "NotFoundError")) },
    });
    const onClose = vi.fn();

    render(<VoicePanel open={true} onClose={onClose} />);
    await waitFor(() => screen.getByText("Error"));

    fireEvent.click(screen.getByRole("button", { name: "End Conversation" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("calls onClose when top close button (×) is clicked", async () => {
    vi.stubGlobal("navigator", {
      ...navigator,
      mediaDevices: { getUserMedia: vi.fn().mockRejectedValue(new DOMException("no mic", "NotFoundError")) },
    });
    const onClose = vi.fn();

    render(<VoicePanel open={true} onClose={onClose} />);
    await waitFor(() => screen.getByText("Error"));

    const closeBtn = screen.getByRole("button", { name: "Close voice mode" });
    fireEvent.click(closeBtn);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("renders inline panel container without modal backdrop or overlay", async () => {
    vi.stubGlobal("navigator", {
      ...navigator,
      mediaDevices: { getUserMedia: vi.fn().mockRejectedValue(new DOMException("no mic", "NotFoundError")) },
    });

    const { getByTestId } = render(<VoicePanel open={true} onClose={vi.fn()} />);
    await waitFor(() => screen.getByText("Error"));

    const inlinePanel = getByTestId("voice-inline-panel");
    expect(inlinePanel).toBeDefined();
    expect(document.querySelector(".voice-overlay")).toBeNull();
    expect(document.querySelector(".voice-card")).not.toBeNull();
  });

  it("shows retry button on error that re-triggers microphone request", async () => {
    const getUserMedia = vi.fn().mockRejectedValue(new DOMException("no mic", "NotFoundError"));
    vi.stubGlobal("navigator", {
      ...navigator,
      mediaDevices: { getUserMedia },
    });

    render(<VoicePanel open={true} onClose={vi.fn()} />);
    await waitFor(() => screen.getByText("Error"));

    const retryBtn = screen.getByRole("button", { name: "Retry voice connection" });
    expect(retryBtn).toBeDefined();

    fireEvent.click(retryBtn);
    await waitFor(() => expect(getUserMedia).toHaveBeenCalledTimes(2));
  });
});
