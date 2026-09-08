import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { SettingsPanel } from "../components/settings/SettingsPanel";
import { api } from "../services/api";
import type { AIKeysStatusResponse } from "../types/api";

const mockStatus: AIKeysStatusResponse = {
  primary: { configured: true, key_preview: "****j0gk", base_url: "http://127.0.0.1:8000/v1", model: "mj-fast" },
  groq: { configured: false, key_preview: null, base_url: "https://api.groq.com/openai/v1", model: "openai/gpt-oss-120b" },
  gemini: {
    configured: false,
    key_preview: null,
    base_url: "https://generativelanguage.googleapis.com/v1beta/openai",
    model: "gemini-3.6-flash",
  },
};

describe("SettingsPanel Component", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    // The panel also renders the Gmail section, which loads its own state on mount.
    // Stub it so these tests stay about the AI keys and don't depend on a backend.
    vi.spyOn(api, "getGmailCredentialsStatus").mockResolvedValue({
      configured: false,
      client_id_preview: null,
      client_secret_configured: false,
    });
    vi.spyOn(api, "getGmailStatus").mockResolvedValue({
      configured: false,
      connected: false,
      account_email: null,
      scopes: [],
      connected_at: null,
    });
  });

  it("renders nothing when closed", () => {
    const { container } = render(<SettingsPanel open={false} onClose={vi.fn()} />);
    expect(container.firstChild).toBeNull();
  });

  it("loads and displays provider configuration status when opened", async () => {
    vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);

    render(<SettingsPanel open={true} onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText(/Configured/)).toBeDefined();
    });
    // Asserted per provider rather than as a count of "Not set" across the whole panel:
    // that count also picked up unrelated sections, so adding one broke this test without
    // anything about the AI providers changing.
    for (const provider of ["Groq", "Google Gemini"]) {
      const row = screen.getByText(provider).closest(".settings-row");
      expect(row?.textContent).toContain("Not set");
    }
    const primaryRow = screen.getByText("Local Gateway (Primary)").closest(".settings-row");
    expect(primaryRow?.textContent).toContain("Configured");
    expect(screen.getByText("http://127.0.0.1:8000/v1")).toBeDefined();
  });

  it("shows an error if loading status fails", async () => {
    vi.spyOn(api, "getAIKeysStatus").mockRejectedValue(new Error("Backend offline"));

    render(<SettingsPanel open={true} onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("Backend offline")).toBeDefined();
    });
  });

  it("save button is disabled until a key is typed", async () => {
    vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
    render(<SettingsPanel open={true} onClose={vi.fn()} />);

    await waitFor(() => screen.getAllByText("Not set"));

    const saveButtons = screen.getAllByText("Save");
    expect((saveButtons[1] as HTMLButtonElement).disabled).toBe(true);
  });

  it("saves a new key and shows confirmation", async () => {
    vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
    const updateSpy = vi.spyOn(api, "updateAIKeys").mockResolvedValue({
      ...mockStatus,
      groq: { ...mockStatus.groq, configured: true, key_preview: "****abcd" },
    });

    render(<SettingsPanel open={true} onClose={vi.fn()} />);
    await waitFor(() => screen.getAllByText("Not set"));

    const inputs = screen.getAllByPlaceholderText("Enter API key");
    fireEvent.change(inputs[0], { target: { value: "gsk_newkeyabcd" } });

    const saveButtons = screen.getAllByText("Save");
    fireEvent.click(saveButtons[1]);

    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith({ groq_api_key: "gsk_newkeyabcd" });
      expect(screen.getByText(/Groq key saved/)).toBeDefined();
    });
  });

  it("shows the backend's validation error when a key is rejected", async () => {
    vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
    vi.spyOn(api, "updateAIKeys").mockRejectedValue(
      new Error("Gemini rejected this key (Unexpected status code 400 from probe.). Double-check you copied the right key for this provider.")
    );

    render(<SettingsPanel open={true} onClose={vi.fn()} />);
    await waitFor(() => screen.getAllByText("Not set"));

    const inputs = screen.getAllByPlaceholderText("Enter API key");
    fireEvent.change(inputs[1], { target: { value: "gsk_wrong_provider_key" } });
    fireEvent.click(screen.getAllByText("Save")[2]);

    await waitFor(() => {
      expect(screen.getByText(/Gemini rejected this key/)).toBeDefined();
    });
    // Rejected input is preserved, not silently cleared, so the user can see and fix it.
    expect((inputs[1] as HTMLInputElement).value).toBe("gsk_wrong_provider_key");
  });

  it("clear button is disabled for an unconfigured provider", async () => {
    vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
    render(<SettingsPanel open={true} onClose={vi.fn()} />);
    await waitFor(() => screen.getAllByText("Not set"));

    const clearButtons = screen.getAllByText("Clear") as HTMLButtonElement[];
    expect(clearButtons[1].disabled).toBe(true); // groq, not configured
    expect(clearButtons[0].disabled).toBe(false); // primary, configured
  });

  it("clears a configured key", async () => {
    vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
    const updateSpy = vi.spyOn(api, "updateAIKeys").mockResolvedValue({
      ...mockStatus,
      primary: { ...mockStatus.primary, configured: false, key_preview: null },
    });

    render(<SettingsPanel open={true} onClose={vi.fn()} />);
    await waitFor(() => screen.getAllByText("Not set"));

    const clearButtons = screen.getAllByText("Clear");
    fireEvent.click(clearButtons[0]);

    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith({ primary_api_key: "" });
      expect(screen.getByText(/Local Gateway \(Primary\) key cleared/)).toBeDefined();
    });
  });

  it("calls onClose when the close button is clicked", async () => {
    vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
    const onClose = vi.fn();
    render(<SettingsPanel open={true} onClose={onClose} />);
    await waitFor(() => screen.getAllByText("Not set"));

    fireEvent.click(screen.getByLabelText("Close settings"));
    expect(onClose).toHaveBeenCalled();
  });
});
