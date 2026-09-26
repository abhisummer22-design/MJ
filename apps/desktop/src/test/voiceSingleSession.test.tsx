import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, waitFor } from "@testing-library/react";
import { VoicePanel } from "../components/voice/VoicePanel";
import { VoiceClient } from "../services/voiceClient";

/**
 * Voice mode must never leave a second session running behind the one on screen.
 *
 * In development React runs every effect twice (mount, unmount, mount), and VoicePanel starts voice from an effect,
 * so the first start is stopped while it is still waiting for the microphone. It used to carry on regardless: it
 * opened the microphone and the connection anyway, nothing held a reference to close them, and two voice sessions
 * answered the same speech - two MJs talking at once. These tests use fakes for everything the browser provides.
 */

/** A microphone stream with one track that records whether it was let go. */
function fakeMicrophone() {
  const track = { stop: vi.fn() };
  return { stream: { getTracks: () => [track] } as unknown as MediaStream, track };
}

class FakeSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static instances: FakeSocket[] = [];
  /** Off, a socket stays "connecting" until the test lets it go. */
  static autoOpen = true;

  binaryType = "";
  readyState = 0;
  closed = false;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: (() => void) | null = null;
  onclose: (() => void) | null = null;

  constructor() {
    FakeSocket.instances.push(this);
    setTimeout(() => {
      if (!FakeSocket.autoOpen || this.closed) return;
      this.readyState = FakeSocket.OPEN;
      this.onopen?.();
    }, 0);
  }

  close() {
    const wasConnecting = this.readyState === FakeSocket.CONNECTING;
    this.closed = true;
    this.readyState = 3;
    // A browser reports a connection that was closed before it opened as an error, and then as closed.
    if (wasConnecting) this.onerror?.();
    this.onclose?.();
  }

  send() {}
}

class FakeAudioContext {
  static instances: FakeAudioContext[] = [];

  sampleRate = 48000;
  currentTime = 0;
  destination = {};

  constructor() {
    FakeAudioContext.instances.push(this);
  }

  createMediaStreamSource() {
    return { connect: vi.fn(), disconnect: vi.fn() };
  }

  createScriptProcessor() {
    return { connect: vi.fn(), disconnect: vi.fn(), onaudioprocess: null };
  }

  close() {
    return Promise.resolve();
  }
}

describe("voice mode leaves at most one session running", () => {
  let microphones: ReturnType<typeof fakeMicrophone>[];

  beforeEach(() => {
    FakeSocket.instances = [];
    FakeSocket.autoOpen = true;
    FakeAudioContext.instances = [];
    microphones = [];

    const getUserMedia = vi.fn(async () => {
      const microphone = fakeMicrophone();
      microphones.push(microphone);
      return microphone.stream;
    });
    vi.stubGlobal("navigator", { ...navigator, mediaDevices: { getUserMedia } });
    vi.stubGlobal("WebSocket", FakeSocket);
    vi.stubGlobal("AudioContext", FakeAudioContext);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("keeps one microphone and one connection live when every effect runs twice, as it does in development", async () => {
    render(
      <StrictMode>
        <VoicePanel open={true} onClose={vi.fn()} />
      </StrictMode>,
    );

    await waitFor(() => expect(FakeAudioContext.instances.length).toBeGreaterThan(0));
    await new Promise((resolve) => setTimeout(resolve, 30)); // let the abandoned start finish giving up

    expect(microphones).toHaveLength(2); // both starts asked for the microphone...
    expect(microphones.filter((microphone) => microphone.track.stop.mock.calls.length === 0)).toHaveLength(1); // ...one let it go
    expect(FakeSocket.instances.filter((socket) => !socket.closed)).toHaveLength(1);
    expect(FakeAudioContext.instances).toHaveLength(1);
  });

  it("lets go of the microphone and never connects when stopped while the microphone is still opening", async () => {
    const microphone = fakeMicrophone();
    let resolveMicrophone!: (stream: MediaStream) => void;
    vi.stubGlobal("navigator", {
      ...navigator,
      mediaDevices: {
        getUserMedia: () =>
          new Promise<MediaStream>((resolve) => {
            resolveMicrophone = resolve;
          }),
      },
    });

    const client = new VoiceClient("http://127.0.0.1:8765", null);
    const started = client.start();
    client.stop();
    resolveMicrophone(microphone.stream);
    await started;

    expect(microphone.track.stop).toHaveBeenCalled();
    expect(FakeSocket.instances).toHaveLength(0);
    expect(FakeAudioContext.instances).toHaveLength(0);
  });

  it("closes the connection and lets go of the microphone when stopped while still connecting", async () => {
    FakeSocket.autoOpen = false;
    const client = new VoiceClient("http://127.0.0.1:8765", null);

    const started = client.start();
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(1));
    client.stop();
    await started;

    expect(FakeSocket.instances[0].closed).toBe(true);
    expect(microphones[0].track.stop).toHaveBeenCalled();
    expect(FakeAudioContext.instances).toHaveLength(0);
  });
});
