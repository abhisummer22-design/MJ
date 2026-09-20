/**
 * Hook for driving voice mode: mic capture, Gemini Live streaming, and playback.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { MicrophoneError } from "../services/microphone";
import { VoiceClient, type VoiceStatus, type VoiceToolStatusDetail } from "../services/voiceClient";
import { api } from "../services/api";
import { getErrorMessage } from "../utils/errors";
import { useChatStore } from "../state/chatStore";

/** What the voice panel shows when voice mode cannot start or breaks: what happened and, for the microphone, what to do. */
export interface VoiceError {
  kind: "microphone" | "connection";
  /** Short, for the status line. */
  label: string;
  message: string;
  hint?: string;
  /** The browser's own wording, kept for whoever has to look into it. */
  detail?: string;
}

const CONNECTION_LABEL = "Voice connection error";

function voiceErrorFrom(err: unknown): VoiceError {
  if (err instanceof MicrophoneError) {
    const { label, message, hint, detail } = err.problem;
    return { kind: "microphone", label, message, hint, detail };
  }
  return { kind: "connection", label: CONNECTION_LABEL, message: getErrorMessage(err, "Failed to start voice mode") };
}

export function useVoice() {
  const [status, setStatus] = useState<VoiceStatus>("idle");
  const [userTranscript, setUserTranscript] = useState("");
  const [assistantTranscript, setAssistantTranscript] = useState("");
  const [toolStatus, setToolStatus] = useState<VoiceToolStatusDetail | null>(null);
  const [error, setError] = useState<VoiceError | null>(null);
  const clientRef = useRef<VoiceClient | null>(null);
  const setVoiceStatus = useChatStore((s) => s.setVoiceStatus);

  const start = useCallback(async () => {
    if (clientRef.current) {
      return;
    }
    setError(null);
    setUserTranscript("");
    setAssistantTranscript("");
    setToolStatus(null);
    setVoiceStatus("connecting");

    const client = new VoiceClient(api.getBaseUrl(), api.getSessionToken(), {
      onStatusChange: (s) => {
        setStatus(s);
        setVoiceStatus(s);
      },
      onTranscriptUser: (text) => {
        setUserTranscript((prev) => prev + text);
        setVoiceStatus("listening");
      },
      onTranscriptAssistant: (text) => {
        setAssistantTranscript((prev) => prev + text);
        setVoiceStatus("speaking");
      },
      onToolStatus: (detail) => {
        setToolStatus(detail);
        if (detail.phase === "started") {
          setVoiceStatus("processing");
        } else {
          setVoiceStatus("listening");
        }
      },
      onTurnComplete: () => {
        setUserTranscript("");
        setAssistantTranscript("");
        setVoiceStatus("listening");
      },
      onError: (message) => {
        setError({ kind: "connection", label: CONNECTION_LABEL, message });
        setStatus("error");
        setVoiceStatus("error");
      },
    });
    clientRef.current = client;

    try {
      await client.start();
    } catch (err) {
      // Whatever was opened before the failure must not stay live behind an error message: when it is the connection
      // that failed, the microphone is already open, and nothing else holds a reference to the client to close it.
      client.stop();
      clientRef.current = null;
      setStatus("idle");
      setVoiceStatus(null);
      setError(voiceErrorFrom(err));
    }
  }, [setVoiceStatus]);

  const stop = useCallback(() => {
    clientRef.current?.stop();
    clientRef.current = null;
    setStatus("idle");
    setVoiceStatus(null);
  }, [setVoiceStatus]);

  // Stop the mic/connection if the component unmounts while voice mode is active - never
  // leave a live microphone stream running behind a closed panel.
  useEffect(() => {
    return () => {
      clientRef.current?.stop();
      clientRef.current = null;
      setVoiceStatus(null);
    };
  }, [setVoiceStatus]);

  return { status, userTranscript, assistantTranscript, toolStatus, error, start, stop };
}
