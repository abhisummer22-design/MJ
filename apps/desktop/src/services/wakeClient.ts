/**
 * Always-on wake word client: streams the microphone to /ws/wake and reports when the
 * engine hears the wake word.
 *
 * Deliberately thin compared to VoiceClient - there is no playback and no session state,
 * because this connection exists only to wait. Detection itself runs locally in the
 * engine, so the audio never leaves the machine.
 */

import { downsampleBuffer, floatTo16BitPCM } from "../audio/pcm";
import { getWebSocketUrl } from "./websocket";

const WAKE_INPUT_SAMPLE_RATE = 16000;
const CAPTURE_BUFFER_SIZE = 4096;

export interface WakeClientCallbacks {
  onDetected?: (wakeWord: string, score: number) => void;
  onDisabled?: () => void;
  onError?: (message: string) => void;
}

export class WakeClient {
  private ws: WebSocket | null = null;
  private audioContext: AudioContext | null = null;
  private micStream: MediaStream | null = null;
  private sourceNode: MediaStreamAudioSourceNode | null = null;
  private processorNode: ScriptProcessorNode | null = null;
  private stopped = false;

  constructor(
    private readonly baseUrl: string,
    private readonly sessionToken: string | null,
    private readonly callbacks: WakeClientCallbacks = {}
  ) {}

  public async start(sessionId: string = "wake-session"): Promise<void> {
    this.stopped = false;

    this.micStream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });

    const wsUrl = `${getWebSocketUrl(this.baseUrl, this.sessionToken, "/ws/wake")}${
      this.sessionToken ? "&" : "?"
    }session_id=${encodeURIComponent(sessionId)}`;

    this.ws = new WebSocket(wsUrl);
    this.ws.binaryType = "arraybuffer";

    await new Promise<void>((resolve, reject) => {
      if (!this.ws) {
        reject(new Error("Wake WebSocket failed to initialize"));
        return;
      }
      this.ws.onopen = () => resolve();
      this.ws.onerror = () => reject(new Error("Failed to connect to the wake word listener"));
    });

    if (!this.ws || this.stopped) {
      this.stop();
      return;
    }

    this.ws.onmessage = (event) => this.handleServerMessage(event);
    this.ws.onerror = () => this.callbacks.onError?.("Wake word listener connection lost");

    this.audioContext = new AudioContext();
    this.sourceNode = this.audioContext.createMediaStreamSource(this.micStream);
    this.processorNode = this.audioContext.createScriptProcessor(CAPTURE_BUFFER_SIZE, 1, 1);
    this.processorNode.onaudioprocess = (event) => this.handleMicAudio(event);
    this.sourceNode.connect(this.processorNode);
    this.processorNode.connect(this.audioContext.destination);
  }

  public stop(): void {
    this.stopped = true;
    this.processorNode?.disconnect();
    this.sourceNode?.disconnect();
    this.micStream?.getTracks().forEach((track) => track.stop());

    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.close();
    }
    this.ws = null;

    void this.audioContext?.close();
    this.audioContext = null;
    this.micStream = null;
    this.sourceNode = null;
    this.processorNode = null;
  }

  private handleMicAudio(event: AudioProcessingEvent): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN || !this.audioContext) {
      return;
    }
    const input = event.inputBuffer.getChannelData(0);
    const downsampled = downsampleBuffer(input, this.audioContext.sampleRate, WAKE_INPUT_SAMPLE_RATE);
    this.ws.send(floatTo16BitPCM(downsampled).buffer);
  }

  private handleServerMessage(event: MessageEvent): void {
    if (typeof event.data !== "string") return;

    try {
      const message = JSON.parse(event.data) as { type?: string; wake_word?: string; score?: number };
      if (message.type === "WAKE_DETECTED") {
        this.callbacks.onDetected?.(message.wake_word || "", message.score ?? 0);
      } else if (message.type === "WAKE_DISABLED") {
        // The engine is the authority on whether always-on listening runs at all.
        this.stop();
        this.callbacks.onDisabled?.();
      }
    } catch {
      // A frame we cannot parse is not worth interrupting listening for.
    }
  }
}
