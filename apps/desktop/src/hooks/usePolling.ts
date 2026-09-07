import { useEffect, useRef } from "react";

/**
 * Runs `callback` on an interval, but only while the window is actually visible.
 *
 * MJ is a desktop assistant people leave open all day, mostly in the background. Three
 * separate pollers (suggestions, preferences, logs) ticking behind a hidden window is
 * work nobody can see the result of - so they pause, and run once immediately when the
 * window comes back so what the user sees is current.
 */
export function usePolling(callback: () => void, intervalMs: number, enabled = true): void {
  const callbackRef = useRef(callback);

  useEffect(() => {
    callbackRef.current = callback;
  }, [callback]);

  useEffect(() => {
    if (!enabled) return;

    let timer: ReturnType<typeof setInterval> | null = null;

    const stop = () => {
      if (timer !== null) {
        clearInterval(timer);
        timer = null;
      }
    };

    const start = () => {
      if (timer === null) {
        timer = setInterval(() => callbackRef.current(), intervalMs);
      }
    };

    const handleVisibility = () => {
      if (document.visibilityState === "hidden") {
        stop();
      } else {
        callbackRef.current();
        start();
      }
    };

    if (document.visibilityState !== "hidden") {
      start();
    }
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      stop();
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [intervalMs, enabled]);
}
