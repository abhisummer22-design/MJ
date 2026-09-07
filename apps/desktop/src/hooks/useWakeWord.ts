import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import { WakeClient } from "../services/wakeClient";

/**
 * Runs always-on wake word listening while the user has it switched on, and calls
 * `onWake` when the engine reports a detection.
 *
 * The preference is re-read periodically so switching it in Settings starts and stops
 * listening without a restart - and so that turning it off actually releases the
 * microphone rather than just ignoring what it hears.
 */

const PREFERENCE_POLL_MS = 15000;

export function useWakeWord(onWake: () => void) {
  const [listening, setListening] = useState(false);
  const clientRef = useRef<WakeClient | null>(null);
  const onWakeRef = useRef(onWake);

  useEffect(() => {
    onWakeRef.current = onWake;
  }, [onWake]);

  useEffect(() => {
    let cancelled = false;

    const stopListening = () => {
      clientRef.current?.stop();
      clientRef.current = null;
      setListening(false);
    };

    const sync = async () => {
      let enabled = false;
      try {
        enabled = (await api.getPreferences()).preferences.wake_word_enabled;
      } catch {
        // Without a readable preference, err on the side of not holding the microphone.
        enabled = false;
      }
      if (cancelled) return;

      if (enabled && !clientRef.current) {
        const client = new WakeClient(api.getBaseUrl(), api.getSessionToken(), {
          onDetected: () => onWakeRef.current(),
          onDisabled: stopListening,
          onError: stopListening,
        });
        clientRef.current = client;
        try {
          await client.start();
          if (cancelled) {
            stopListening();
            return;
          }
          setListening(true);
        } catch {
          stopListening();
        }
      } else if (!enabled && clientRef.current) {
        stopListening();
      }
    };

    void sync();
    // Kept on a plain interval rather than the visibility-aware poller: the point of
    // this check is to release the microphone when the user switches always-on
    // listening off, and that has to happen whether or not the window is on screen.
    const timer = setInterval(() => void sync(), PREFERENCE_POLL_MS);

    return () => {
      cancelled = true;
      clearInterval(timer);
      stopListening();
    };
  }, []);

  return { listening };
}
