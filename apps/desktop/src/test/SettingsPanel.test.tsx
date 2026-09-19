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
  provider_order: "primary,groq,gemini",
};

describe("SettingsPanel Component", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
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
    expect(screen.getAllByText("Not set")).toHaveLength(2);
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
  describe("which AI answers first", () => {
    it("shows the order the providers are tried in", async () => {
      vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
      render(<SettingsPanel open={true} onClose={vi.fn()} />);

      await waitFor(() => {
        expect(screen.getByText(/MJ tries these in order: Local Gateway → Groq → Gemini/)).toBeDefined();
      });
      expect((screen.getByLabelText("Ask first") as HTMLSelectElement).value).toBe("primary,groq,gemini");
    });

    it("lets the user put Gemini first, and says what changed", async () => {
      vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
      const updateSpy = vi
        .spyOn(api, "updateAIKeys")
        .mockResolvedValue({ ...mockStatus, provider_order: "gemini,primary,groq" });
      render(<SettingsPanel open={true} onClose={vi.fn()} />);
      const select = (await screen.findByLabelText("Ask first")) as HTMLSelectElement;

      fireEvent.change(select, { target: { value: "gemini,primary,groq" } });

      await waitFor(() => {
        expect(updateSpy).toHaveBeenCalledWith({ provider_order: "gemini,primary,groq" });
        expect(screen.getByText(/Now asking: Gemini → Local Gateway → Groq/)).toBeDefined();
      });
      expect(select.value).toBe("gemini,primary,groq");
    });

    it("shows an order that is not one of the presets instead of hiding it", async () => {
      vi.spyOn(api, "getAIKeysStatus").mockResolvedValue({ ...mockStatus, provider_order: "groq,primary" });
      render(<SettingsPanel open={true} onClose={vi.fn()} />);

      const select = (await screen.findByLabelText("Ask first")) as HTMLSelectElement;

      expect(select.value).toBe("groq,primary");
      expect(screen.getByText("Custom: Groq → Local Gateway")).toBeDefined();
    });

    it("shows the backend's message if the order is refused", async () => {
      vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
      vi.spyOn(api, "updateAIKeys").mockRejectedValue(new Error("Unknown AI provider 'gemni'."));
      render(<SettingsPanel open={true} onClose={vi.fn()} />);
      const select = await screen.findByLabelText("Ask first");

      fireEvent.change(select, { target: { value: "gemini,primary,groq" } });

      await waitFor(() => {
        expect(screen.getByText("Unknown AI provider 'gemni'.")).toBeDefined();
      });
      expect((select as HTMLSelectElement).value).toBe("primary,groq,gemini");
    });
  });

  describe("Gemini model", () => {
    it("starts from the saved model and only offers to save a change", async () => {
      vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
      render(<SettingsPanel open={true} onClose={vi.fn()} />);
      const input = (await screen.findByLabelText("Gemini model")) as HTMLInputElement;

      await waitFor(() => expect(input.value).toBe("gemini-3.6-flash"));
      const save = screen.getByText("Save model") as HTMLButtonElement;
      expect(save.disabled).toBe(true);

      fireEvent.change(input, { target: { value: "gemini-3.1-pro-preview" } });
      expect(save.disabled).toBe(false);

      fireEvent.change(input, { target: { value: "   " } });
      expect(save.disabled).toBe(true);
    });

    it("saves the model that was typed", async () => {
      vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
      const updateSpy = vi.spyOn(api, "updateAIKeys").mockResolvedValue({
        ...mockStatus,
        gemini: { ...mockStatus.gemini, model: "gemini-3.1-pro-preview" },
      });
      render(<SettingsPanel open={true} onClose={vi.fn()} />);
      const input = (await screen.findByLabelText("Gemini model")) as HTMLInputElement;
      await waitFor(() => expect(input.value).toBe("gemini-3.6-flash"));

      fireEvent.change(input, { target: { value: " gemini-3.1-pro-preview " } });
      fireEvent.click(screen.getByText("Save model"));

      await waitFor(() => {
        expect(updateSpy).toHaveBeenCalledWith({ gemini_model: "gemini-3.1-pro-preview" });
        expect(screen.getByText("Gemini will use gemini-3.1-pro-preview.")).toBeDefined();
      });
      expect(input.value).toBe("gemini-3.1-pro-preview");
    });

    it("keeps what was typed and shows the reason when the model is refused", async () => {
      vi.spyOn(api, "getAIKeysStatus").mockResolvedValue(mockStatus);
      vi.spyOn(api, "updateAIKeys").mockRejectedValue(new Error("'bad model' does not look like a Gemini model id."));
      render(<SettingsPanel open={true} onClose={vi.fn()} />);
      const input = (await screen.findByLabelText("Gemini model")) as HTMLInputElement;
      await waitFor(() => expect(input.value).toBe("gemini-3.6-flash"));

      fireEvent.change(input, { target: { value: "bad model" } });
      fireEvent.click(screen.getByText("Save model"));

      await waitFor(() => {
        expect(screen.getByText(/does not look like a Gemini model id/)).toBeDefined();
      });
      expect(input.value).toBe("bad model");
    });
  });
});
