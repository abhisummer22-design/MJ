/**
 * Hook for driving voice mode: mic capture, Gemini Live streaming, and playback.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { VoiceClient, type VoiceStatus, type VoiceToolStatusDetail } from "../services/voiceClient";
import { api } from "../services/api";
import { getErrorMessage } from "../utils/errors";

export function useVoice() {
  const [status, setStatus] = useState<VoiceStatus>("idle");
  const [userTranscript, setUserTranscript] = useState("");
  const [assistantTranscript, setAssistantTranscript] = useState("");
  const [toolStatus, setToolStatus] = useState<VoiceToolStatusDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const clientRef = useRef<VoiceClient | null>(null);

  const start = useCallback(async () => {
    if (clientRef.current) {
      return;
    }
    setError(null);
    setUserTranscript("");
    setAssistantTranscript("");
    setToolStatus(null);

    const client = new VoiceClient(api.getBaseUrl(), api.getSessionToken(), {
      onStatusChange: setStatus,
      onTranscriptUser: (text) => setUserTranscript((prev) => prev + text),
      onTranscriptAssistant: (text) => setAssistantTranscript((prev) => prev + text),
      onToolStatus: setToolStatus,
      onTurnComplete: () => {
        setUserTranscript("");
        setAssistantTranscript("");
      },
      onError: (message) => {
        setError(message);
        setStatus("error");
      },
    });
    clientRef.current = client;

    try {
      await client.start();
    } catch (err) {
      clientRef.current = null;
      setStatus("idle");
      setError(getErrorMessage(err, "Failed to start voice mode"));
    }
  }, []);

  const stop = useCallback(() => {
    clientRef.current?.stop();
    clientRef.current = null;
    setStatus("idle");
  }, []);

  // Stop the mic/connection if the component unmounts while voice mode is active - never
  // leave a live microphone stream running behind a closed panel.
  useEffect(() => {
    return () => {
      clientRef.current?.stop();
      clientRef.current = null;
    };
  }, []);

  return { status, userTranscript, assistantTranscript, toolStatus, error, start, stop };
}
