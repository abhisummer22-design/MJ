import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, waitFor } from "@testing-library/react";
import { useWakeWord } from "../hooks/useWakeWord";
import { api } from "../services/api";
import * as wakeClientModule from "../services/wakeClient";
import type { PreferencesResponse } from "../types/api";

const prefs = (wakeEnabled: boolean): PreferencesResponse => ({
  preferences: {
    reply_language: "auto",
    reply_style: "short",
    voice_name: "Kore",
    memory_capture_enabled: true,
    proactive_enabled: false,
    wake_word_enabled: wakeEnabled,
    wake_word: "hey_jarvis",
  },
  options: {},
});

function Harness({ onWake }: { onWake: () => void }) {
  const { listening } = useWakeWord(onWake);
  return <div data-testid="state">{listening ? "listening" : "idle"}</div>;
}

describe("useWakeWord", () => {
  let started: number;
  let stopped: number;
  let detectCallback: (() => void) | null;

  beforeEach(() => {
    vi.restoreAllMocks();
    started = 0;
    stopped = 0;
    detectCallback = null;

    vi.spyOn(wakeClientModule, "WakeClient").mockImplementation(function (
      this: any,
      _baseUrl: string,
      _token: string | null,
      callbacks: wakeClientModule.WakeClientCallbacks = {}
    ) {
      detectCallback = () => callbacks.onDetected?.("hey_jarvis", 0.99);
      this.start = async () => {
        started += 1;
      };
      this.stop = () => {
        stopped += 1;
      };
      return this;
    } as any);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("does not touch the microphone while the preference is off", async () => {
    vi.spyOn(api, "getPreferences").mockResolvedValue(prefs(false));

    const { getByTestId } = render(<Harness onWake={vi.fn()} />);

    await waitFor(() => expect(api.getPreferences).toHaveBeenCalled());
    expect(started).toBe(0);
    expect(getByTestId("state").textContent).toBe("idle");
  });

  it("starts listening once the preference is on", async () => {
    vi.spyOn(api, "getPreferences").mockResolvedValue(prefs(true));

    const { getByTestId } = render(<Harness onWake={vi.fn()} />);

    await waitFor(() => expect(started).toBe(1));
    await waitFor(() => expect(getByTestId("state").textContent).toBe("listening"));
  });

  it("calls onWake when the engine reports a detection", async () => {
    vi.spyOn(api, "getPreferences").mockResolvedValue(prefs(true));
    const onWake = vi.fn();

    render(<Harness onWake={onWake} />);
    await waitFor(() => expect(started).toBe(1));

    detectCallback?.();

    expect(onWake).toHaveBeenCalledTimes(1);
  });

  it("releases the microphone when unmounted", async () => {
    vi.spyOn(api, "getPreferences").mockResolvedValue(prefs(true));

    const { unmount } = render(<Harness onWake={vi.fn()} />);
    await waitFor(() => expect(started).toBe(1));

    unmount();

    expect(stopped).toBeGreaterThan(0);
  });

  it("stays idle when the preference cannot be read", async () => {
    vi.spyOn(api, "getPreferences").mockRejectedValue(new Error("Backend offline"));

    const { getByTestId } = render(<Harness onWake={vi.fn()} />);

    await waitFor(() => expect(api.getPreferences).toHaveBeenCalled());
    expect(started).toBe(0);
    expect(getByTestId("state").textContent).toBe("idle");
  });
});
