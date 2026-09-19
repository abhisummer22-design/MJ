import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { SettingsPanel } from "../components/settings/SettingsPanel";
import { api } from "../services/api";
import type { AIKeysStatusResponse, PreferencesResponse } from "../types/api";

const mockStatus: AIKeysStatusResponse = {
  primary: { configured: true, key_preview: "****j0gk", base_url: "http://127.0.0.1:8000/v1", model: "mj-fast" },
  groq: { configured: false, key_preview: null, base_url: "https://api.groq.com/openai/v1", model: "openai/gpt-oss-120b" },
  gemini: {
    configured: false,
    key_preview: null,
    base_url: "https://generativelanguage.googleapis.com/v1beta/openai",
    model: "gemini-3.6-flash",
  },
  provider_order: "primary,groq,gemini",
};

const mockPrefs: PreferencesResponse = {
  preferences: {
    reply_language: "auto",
    reply_style: "short",
    voice_name: "Kore",
    memory_capture_enabled: true,
    proactive_enabled: false,
    wake_word_enabled: false,
    wake_word: "hey_jarvis",
  },
  options: {
    reply_language: ["auto", "hinglish", "hindi", "english"],
    reply_style: ["short", "detailed"],
    voice_name: ["Kore", "Leda", "Aoede", "Puck", "Charon"],
    wake_word: ["hey_jarvis", "hey_mycroft", "alexa", "hey_rhasspy"],
  },
};

describe("SettingsPanel preferences section", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
  });

  it("loads and shows the current preferences", async () => {
    vi.spyOn(api, "getPreferences").mockResolvedValue(mockPrefs);

    render(<SettingsPanel open={true} onClose={vi.fn()} />);

    await waitFor(() => {
      expect((screen.getByLabelText("Reply language") as HTMLSelectElement).value).toBe("auto");
    });
    expect((screen.getByLabelText("Voice") as HTMLSelectElement).value).toBe("Kore");
    expect((screen.getByLabelText("Remember what I tell it") as HTMLInputElement).checked).toBe(true);
  });

  it("saves a changed preference immediately", async () => {
    vi.spyOn(api, "getPreferences").mockResolvedValue(mockPrefs);
    const updateSpy = vi.spyOn(api, "updatePreferences").mockResolvedValue({
      ...mockPrefs,
      preferences: { ...mockPrefs.preferences, reply_language: "english" },
    });

    render(<SettingsPanel open={true} onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByLabelText("Reply language")).toBeDefined());

    fireEvent.change(screen.getByLabelText("Reply language"), { target: { value: "english" } });

    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith({ reply_language: "english" });
    });
    await waitFor(() => {
      expect((screen.getByLabelText("Reply language") as HTMLSelectElement).value).toBe("english");
    });
  });

  it("saves the memory toggle as a boolean", async () => {
    vi.spyOn(api, "getPreferences").mockResolvedValue(mockPrefs);
    const updateSpy = vi.spyOn(api, "updatePreferences").mockResolvedValue({
      ...mockPrefs,
      preferences: { ...mockPrefs.preferences, memory_capture_enabled: false },
    });

    render(<SettingsPanel open={true} onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByLabelText("Remember what I tell it")).toBeDefined());

    fireEvent.click(screen.getByLabelText("Remember what I tell it"));

    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith({ memory_capture_enabled: false });
    });
  });

  it("offers every option the backend reports", async () => {
    vi.spyOn(api, "getPreferences").mockResolvedValue(mockPrefs);

    render(<SettingsPanel open={true} onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByLabelText("Voice")).toBeDefined());

    const voiceOptions = Array.from((screen.getByLabelText("Voice") as HTMLSelectElement).options).map((o) => o.value);
    expect(voiceOptions).toEqual(["Kore", "Leda", "Aoede", "Puck", "Charon"]);
  });

  it("reports a preferences failure without hiding the API key section", async () => {
    vi.spyOn(api, "getPreferences").mockRejectedValue(new Error("Preferences unavailable"));

    render(<SettingsPanel open={true} onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("Preferences unavailable")).toBeDefined();
    });
    // The key rows still render - one section failing must not blank the other.
    expect(screen.getByText("Local Gateway (Primary)")).toBeDefined();
  });
});
