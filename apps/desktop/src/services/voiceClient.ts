/**
 * Voice mode client: captures the microphone, streams it to /ws/voice as 16kHz PCM16,
 * and plays back the 24kHz PCM16 audio and events that come back.
 *
 * Uses ScriptProcessorNode rather than an AudioWorklet - deprecated, but a single file with
 * no separate module to load and resolve a URL for in both dev and a packaged build. That
 * second failure mode (a worklet silently failing to load) is much harder to diagnose than
 * ScriptProcessorNode's known downside (main-thread jank), and this path can't be exercised
 * by an automated test - simpler and more diagnosable won over marginally better.
 */

import { downsampleBuffer, floatTo16BitPCM, int16ToFloat32 } from "../audio/pcm";
import { openMicrophone } from "./microphone";
import { getWebSocketUrl } from "./websocket";

export type VoiceStatus = "idle" | "connecting" | "listening" | "error";

export interface VoiceToolStatusDetail {
  phase: "started" | "finished";
  tool: string;
  args?: Record<string, unknown>;
  status?: string;
  summary?: string;
}

export interface VoiceClientCallbacks {
  onStatusChange?: (status: VoiceStatus) => void;
  onTranscriptUser?: (text: string) => void;
  onTranscriptAssistant?: (text: string) => void;
  onToolStatus?: (detail: VoiceToolStatusDetail) => void;
  onInterrupted?: () => void;
  onTurnComplete?: () => void;
  onError?: (message: string) => void;
}

const VOICE_INPUT_SAMPLE_RATE = 16000;
const VOICE_OUTPUT_SAMPLE_RATE = 24000;
const CAPTURE_BUFFER_SIZE = 4096;

interface VoiceServerEvent {
  type: string;
  text?: string | null;
  detail?: Record<string, unknown>;
}

export class VoiceClient {
  private ws: WebSocket | null = null;
  private audioContext: AudioContext | null = null;
  private micStream: MediaStream | null = null;
  private sourceNode: MediaStreamAudioSourceNode | null = null;
  private processorNode: ScriptProcessorNode | null = null;
  private playbackQueueEndsAt = 0;
  private activeSources: AudioBufferSourceNode[] = [];
  private callbacks: VoiceClientCallbacks;
  /**
   * Set by stop(). A start() that is still waiting for the microphone or the connection when it is set has to give up
   * when it wakes: stop() can only let go of what exists at that moment, so without this the abandoned start goes on to
   * open the microphone and the connection anyway, and nothing holds a reference to close them - a second, unstoppable
   * voice session that answers the same speech, so that two MJs talk at once.
   */
  private stopped = false;

  constructor(
    private readonly baseUrl: string,
    private readonly sessionToken: string | null,
    callbacks: VoiceClientCallbacks = {}
  ) {
    this.callbacks = callbacks;
  }

  public async start(sessionId: string = "voice-session"): Promise<void> {
    this.stopped = false;
    this.callbacks.onStatusChange?.("connecting");

    let micStream: MediaStream;
    try {
      micStream = await openMicrophone({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      });
    } catch (error) {
      // Stopped while the microphone was being opened: the caller has moved on, so this failure is not news.
      if (this.stopped) return;
      throw error;
    }
    if (this.stopped) {
      // Nothing else exists yet, so the microphone is all there is to let go of.
      micStream.getTracks().forEach((track) => track.stop());
      return;
    }
    this.micStream = micStream;

    const wsUrl = `${getWebSocketUrl(this.baseUrl, this.sessionToken, "/ws/voice")}${
      this.sessionToken ? "&" : "?"
    }session_id=${encodeURIComponent(sessionId)}`;

    this.ws = new WebSocket(wsUrl);
    this.ws.binaryType = "arraybuffer";

    try {
      await new Promise<void>((resolve, reject) => {
        if (!this.ws) {
          reject(new Error("Voice WebSocket failed to initialize"));
          return;
        }
        this.ws.onopen = () => resolve();
        this.ws.onerror = () => reject(new Error("Failed to connect to voice service"));
      });
    } catch (error) {
      // Stopped while connecting: stop() closed the connection itself, and that is what raised this.
      if (this.stopped) return;
      throw error;
    }

    if (this.stopped) {
      this.release();
      return;
    }
    if (!this.ws) {
      return;
    }
    this.ws.onmessage = (event) => this.handleServerMessage(event);
    this.ws.onclose = () => this.callbacks.onStatusChange?.("idle");
    this.ws.onerror = () => this.callbacks.onError?.("Voice connection lost");

    this.audioContext = new AudioContext();
    this.playbackQueueEndsAt = this.audioContext.currentTime;

    this.sourceNode = this.audioContext.createMediaStreamSource(this.micStream);
    this.processorNode = this.audioContext.createScriptProcessor(CAPTURE_BUFFER_SIZE, 1, 1);
    this.processorNode.onaudioprocess = (event) => this.handleMicAudio(event);
    this.sourceNode.connect(this.processorNode);
    // ScriptProcessorNode only fires onaudioprocess while connected into a graph that
    // reaches the destination. Its output buffer is never written to, so this stays silent.
    this.processorNode.connect(this.audioContext.destination);

    this.callbacks.onStatusChange?.("listening");
  }

  public stop(): void {
    this.stopped = true;
    this.release();
    this.callbacks.onStatusChange?.("idle");
  }

  /** Lets go of everything this client holds - the microphone, the connection, playback - without telling anyone. */
  private release(): void {
    this.processorNode?.disconnect();
    this.sourceNode?.disconnect();
    this.micStream?.getTracks().forEach((track) => track.stop());
    this.stopPlayback();

    // A connection still being made has to be closed too, or it opens later with nothing left to close it.
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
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
    const downsampled = downsampleBuffer(input, this.audioContext.sampleRate, VOICE_INPUT_SAMPLE_RATE);
    const pcm16 = floatTo16BitPCM(downsampled);
    this.ws.send(pcm16.buffer);
  }

  private handleServerMessage(event: MessageEvent): void {
    if (event.data instanceof ArrayBuffer) {
      this.playAudioChunk(event.data);
      return;
    }

    let parsed: VoiceServerEvent;
    try {
      parsed = JSON.parse(event.data);
    } catch {
      return;
    }

    switch (parsed.type) {
      case "transcript_user":
        if (parsed.text) this.callbacks.onTranscriptUser?.(parsed.text);
        break;
      case "transcript_assistant":
        if (parsed.text) this.callbacks.onTranscriptAssistant?.(parsed.text);
        break;
      case "tool_status":
        if (parsed.detail) this.callbacks.onToolStatus?.(parsed.detail as unknown as VoiceToolStatusDetail);
        break;
      case "interrupted":
        this.stopPlayback();
        this.callbacks.onInterrupted?.();
        break;
      case "turn_complete":
        this.callbacks.onTurnComplete?.();
        break;
      case "error": {
        const message = (parsed.detail?.message as string) || "Voice error";
        this.callbacks.onError?.(message);
        break;
      }
    }
  }

  private playAudioChunk(buffer: ArrayBuffer): void {
    if (!this.audioContext) {
      return;
    }
    const int16 = new Int16Array(buffer);
    const float32 = int16ToFloat32(int16);
    const audioBuffer = this.audioContext.createBuffer(1, float32.length, VOICE_OUTPUT_SAMPLE_RATE);
    audioBuffer.copyToChannel(float32, 0);

    const source = this.audioContext.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(this.audioContext.destination);

    // Schedule back-to-back rather than immediately, so chunks play gaplessly instead of
    // each restarting at "now" and stepping on the one before it.
    const now = this.audioContext.currentTime;
    const startAt = Math.max(now, this.playbackQueueEndsAt);
    source.start(startAt);
    this.playbackQueueEndsAt = startAt + audioBuffer.duration;

    this.activeSources.push(source);
    source.onended = () => {
      this.activeSources = this.activeSources.filter((s) => s !== source);
    };
  }

  /** Stops everything queued/playing immediately - used for barge-in (server "interrupted"
   * event) and on shutdown. Not used for MJ finishing normally; playback just drains. */
  private stopPlayback(): void {
    for (const source of this.activeSources) {
      try {
        source.stop();
      } catch {
        // Already stopped/ended - fine to ignore.
      }
    }
    this.activeSources = [];
    if (this.audioContext) {
      this.playbackQueueEndsAt = this.audioContext.currentTime;
    }
  }
}
