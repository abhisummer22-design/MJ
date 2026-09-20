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
      expect(screen.getByText("No microphone was found.")).toBeDefined();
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

  describe("when the microphone cannot be used", () => {
    const refuseWith = (name: string, message: string) =>
      vi.stubGlobal("navigator", {
        ...navigator,
        mediaDevices: { getUserMedia: vi.fn().mockRejectedValue(new DOMException(message, name)) },
      });

    it("says what to try when the browser could not start it, and keeps the browser's own words", async () => {
      refuseWith("NotReadableError", "Could not start audio source");

      render(<VoicePanel open={true} onClose={vi.fn()} />);

      await waitFor(() => screen.getByText("The microphone could not be started."));
      expect(screen.getByText("Microphone could not start")).toBeDefined(); // the status line
      expect(screen.getByText(/security software may be blocking it/)).toBeDefined();
      expect(screen.getByText(/msedgewebview2\.exe/)).toBeDefined();
      expect(screen.getByText("NotReadableError: Could not start audio source")).toBeDefined();
      expect(screen.queryByText("Microphone connection error")).toBeNull();
    });

    it("says where to allow it when it is blocked", async () => {
      refuseWith("NotAllowedError", "Permission denied");

      render(<VoicePanel open={true} onClose={vi.fn()} />);

      await waitFor(() => screen.getByText("MJ is not allowed to use the microphone."));
      expect(screen.getByText("Microphone blocked")).toBeDefined();
      expect(screen.getByText(/Privacy & security > Microphone/)).toBeDefined();
    });

    it("offers to retry the microphone", async () => {
      refuseWith("NotReadableError", "Could not start audio source");

      render(<VoicePanel open={true} onClose={vi.fn()} />);

      await waitFor(() => screen.getByText("↻ Retry Microphone"));
    });
  });

  describe("when it is the connection to the voice service that fails", () => {
    class SocketThatCannotConnect {
      static OPEN = 1;
      binaryType = "";
      readyState = 0;
      onopen: (() => void) | null = null;
      onerror: (() => void) | null = null;
      onmessage: (() => void) | null = null;
      onclose: (() => void) | null = null;
      constructor() {
        setTimeout(() => this.onerror?.(), 0);
      }
      close() {}
      send() {}
    }

    it("does not blame the microphone, and does not leave it open behind the error", async () => {
      const stopTrack = vi.fn();
      const stream = { getTracks: () => [{ stop: stopTrack }] } as unknown as MediaStream;
      vi.stubGlobal("navigator", { ...navigator, mediaDevices: { getUserMedia: vi.fn().mockResolvedValue(stream) } });
      vi.stubGlobal("WebSocket", SocketThatCannotConnect);

      render(<VoicePanel open={true} onClose={vi.fn()} />);

      await waitFor(() => screen.getByText("Failed to connect to voice service"));
      expect(screen.getByText("Voice connection error")).toBeDefined(); // the status line
      expect(screen.queryByText(/security software/)).toBeNull();
      expect(screen.getByText("↻ Retry")).toBeDefined();
      expect(stopTrack).toHaveBeenCalled();
    });
  });
});
