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

    // Only the client the panel currently holds may change what the panel shows. One that was stopped or replaced while
    // it was still starting (React runs every effect twice in development) must not touch the status or the transcript
    // of the one that replaced it, and a socket that closes late must not report "idle" over a new session.
    const isCurrent = () => clientRef.current === client;

    const client: VoiceClient = new VoiceClient(api.getBaseUrl(), api.getSessionToken(), {
      onStatusChange: (s) => {
        if (!isCurrent()) return;
        setStatus(s);
        setVoiceStatus(s);
      },
      onTranscriptUser: (text) => {
        if (!isCurrent()) return;
        setUserTranscript((prev) => prev + text);
        setVoiceStatus("listening");
      },
      onTranscriptAssistant: (text) => {
        if (!isCurrent()) return;
        setAssistantTranscript((prev) => prev + text);
        setVoiceStatus("speaking");
      },
      onToolStatus: (detail) => {
        if (!isCurrent()) return;
        setToolStatus(detail);
        if (detail.phase === "started") {
          setVoiceStatus("processing");
        } else {
          setVoiceStatus("listening");
        }
      },
      onTurnComplete: () => {
        if (!isCurrent()) return;
        setUserTranscript("");
        setAssistantTranscript("");
        setVoiceStatus("listening");
      },
      onError: (message) => {
        if (!isCurrent()) return;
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
      // A start that was stopped or replaced meanwhile is not this panel's error to show, nor its reference to clear.
      if (!isCurrent()) return;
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
