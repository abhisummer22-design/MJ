import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { GmailSection } from "../components/settings/GmailSection";
import { api } from "../services/api";

const notConnected = {
  configured: false,
  connected: false,
  account_email: null,
  scopes: [],
  connected_at: null,
};

const noCredentials = {
  configured: false,
  client_id_preview: null,
  client_secret_configured: false,
};

describe("GmailSection", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "getGmailCredentialsStatus").mockResolvedValue(noCredentials);
    vi.spyOn(api, "getGmailStatus").mockResolvedValue(notConnected);
  });

  it("shows that no account is connected yet", async () => {
    render(<GmailSection />);

    expect(await screen.findByText("Not connected")).toBeInTheDocument();
  });

  it("will not offer to connect before credentials exist", async () => {
    /* Connecting without an OAuth client cannot succeed, so the button that starts it
       stays disabled rather than failing after the user clicks it. */
    render(<GmailSection />);

    const connect = await screen.findByRole("button", { name: /connect gmail/i });
    expect(connect).toBeDisabled();
  });

  it("enables connecting once credentials are configured", async () => {
    vi.spyOn(api, "getGmailCredentialsStatus").mockResolvedValue({
      configured: true,
      client_id_preview: "****abcd",
      client_secret_configured: true,
    });

    render(<GmailSection />);

    await waitFor(async () => {
      expect(await screen.findByRole("button", { name: /connect gmail/i })).toBeEnabled();
    });
  });

  it("shows which account is connected", async () => {
    vi.spyOn(api, "getGmailCredentialsStatus").mockResolvedValue({
      configured: true,
      client_id_preview: "****abcd",
      client_secret_configured: true,
    });
    vi.spyOn(api, "getGmailStatus").mockResolvedValue({
      configured: true,
      connected: true,
      account_email: "me@example.com",
      scopes: ["https://www.googleapis.com/auth/gmail.readonly"],
      connected_at: "2026-09-08T00:00:00Z",
    });

    render(<GmailSection />);

    expect(await screen.findByText(/Connected: me@example.com/)).toBeInTheDocument();
  });

  it("saves the credentials that were typed in", async () => {
    const update = vi.spyOn(api, "updateGmailCredentials").mockResolvedValue({
      configured: true,
      client_id_preview: "****wxyz",
      client_secret_configured: true,
    });
    render(<GmailSection />);

    fireEvent.change(await screen.findByPlaceholderText("Client ID"), {
      target: { value: "my-client-id" },
    });
    fireEvent.change(screen.getByPlaceholderText("Client secret"), { target: { value: "my-secret" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(update).toHaveBeenCalledWith({ client_id: "my-client-id", client_secret: "my-secret" });
    });
  });

  it("reports a failed connection attempt instead of leaving it silent", async () => {
    vi.spyOn(api, "getGmailCredentialsStatus").mockResolvedValue({
      configured: true,
      client_id_preview: "****abcd",
      client_secret_configured: true,
    });
    vi.spyOn(api, "connectGmail").mockResolvedValue({
      status: { ...notConnected, configured: true },
      error: "Gmail authorization failed: access_denied.",
    });
    render(<GmailSection />);

    fireEvent.click(await screen.findByRole("button", { name: /connect gmail/i }));

    expect(await screen.findByText(/access_denied/)).toBeInTheDocument();
  });

  it("does not claim disconnecting revoked access on Google's side", async () => {
    /* It only deletes MJ's stored copy; the user has to revoke access in their Google
       account themselves, and the wording must not suggest otherwise. */
    vi.spyOn(api, "getGmailCredentialsStatus").mockResolvedValue({
      configured: true,
      client_id_preview: "****abcd",
      client_secret_configured: true,
    });
    vi.spyOn(api, "getGmailStatus").mockResolvedValue({
      configured: true,
      connected: true,
      account_email: "me@example.com",
      scopes: [],
      connected_at: null,
    });
    vi.spyOn(api, "disconnectGmail").mockResolvedValue({
      disconnected: true,
      status: { ...notConnected, configured: true },
    });
    render(<GmailSection />);

    fireEvent.click(await screen.findByRole("button", { name: "Disconnect" }));

    const message = await screen.findByText(/stored access has been deleted/i);
    expect(message.textContent).not.toMatch(/revoked/i);
  });

  it("explains where the credentials come from", async () => {
    render(<GmailSection />);

    fireEvent.click(await screen.findByRole("button", { name: /how do i get these credentials/i }));

    expect(screen.getByText(/Desktop app/)).toBeInTheDocument();
  });
});
