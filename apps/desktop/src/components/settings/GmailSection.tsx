import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../services/api";
import type { GmailConnectionStatus, GmailCredentialsStatus } from "../../types/api";

/**
 * Gmail setup and connection (Phase 4).
 *
 * Two distinct steps, kept visually separate because the fix for each is different: the
 * OAuth client credentials (created once, in the Google Cloud console - nothing MJ can do
 * on the user's behalf), and authorizing an account with them. Showing a single
 * "not working" state would leave the user guessing which half is missing.
 */
export const GmailSection: React.FC = () => {
  const [credentials, setCredentials] = useState<GmailCredentialsStatus | null>(null);
  const [connection, setConnection] = useState<GmailConnectionStatus | null>(null);
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [busy, setBusy] = useState<"saving" | "connecting" | "disconnecting" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [showSetup, setShowSetup] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setError(null);
      const [creds, conn] = await Promise.all([api.getGmailCredentialsStatus(), api.getGmailStatus()]);
      setCredentials(creds);
      setConnection(conn);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not read the Gmail settings.");
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const handleSaveCredentials = async () => {
    if (!clientId.trim() && !clientSecret.trim()) return;
    try {
      setBusy("saving");
      setError(null);
      setMessage(null);
      const payload: { client_id?: string; client_secret?: string } = {};
      if (clientId.trim()) payload.client_id = clientId.trim();
      if (clientSecret.trim()) payload.client_secret = clientSecret.trim();
      setCredentials(await api.updateGmailCredentials(payload));
      setClientId("");
      setClientSecret("");
      setMessage("Credentials saved.");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the credentials.");
    } finally {
      setBusy(null);
    }
  };

  const handleConnect = async () => {
    try {
      setBusy("connecting");
      setError(null);
      setMessage(null);
      const result = await api.connectGmail();
      setConnection(result.status);
      if (result.error) {
        setError(result.error);
      } else {
        setMessage(`Connected as ${result.status.account_email ?? "your account"}.`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not connect the account.");
    } finally {
      setBusy(null);
    }
  };

  const handleDisconnect = async () => {
    try {
      setBusy("disconnecting");
      setError(null);
      setMessage(null);
      const result = await api.disconnectGmail();
      setConnection(result.status);
      // Deliberately precise: this deletes MJ's copy of the authorization. Only the user
      // can revoke MJ's access on Google's side, so don't imply that happened here.
      setMessage("Disconnected. MJ's stored access has been deleted from this machine.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not disconnect the account.");
    } finally {
      setBusy(null);
    }
  };

  const configured = credentials?.configured ?? false;
  const connected = connection?.connected ?? false;

  return (
    <div className="gmail-section">
      <h3 className="settings-section-title">Gmail</h3>
      <p className="settings-hint">
        Lets MJ read, search, and summarize your mail, and draft replies. Sending always asks you
        first.
      </p>

      <div className="gmail-status-row">
        <span className={`settings-badge ${connected ? "settings-badge-on" : "settings-badge-off"}`}>
          {connected ? `Connected: ${connection?.account_email ?? "account"}` : "Not connected"}
        </span>
        {!configured && <span className="settings-badge settings-badge-off">No credentials yet</span>}
      </div>

      {error && <div className="settings-error">{error}</div>}
      {message && <div className="settings-success">{message}</div>}

      <button type="button" className="gmail-setup-toggle" onClick={() => setShowSetup((v) => !v)}>
        {showSetup ? "Hide setup steps" : "How do I get these credentials?"}
      </button>

      {showSetup && (
        <ol className="gmail-setup-steps">
          <li>
            Open the Google Cloud console and create a project (or pick an existing one).
          </li>
          <li>Enable the Gmail API for that project.</li>
          <li>
            Under Credentials, create an OAuth client ID with application type{" "}
            <strong>Desktop app</strong>.
          </li>
          <li>Copy the client ID and client secret it shows you into the fields below.</li>
          <li>
            While the project is in testing mode, add your own Gmail address as a test user, or
            Google will refuse the sign-in.
          </li>
        </ol>
      )}

      <div className="settings-row">
        <div className="settings-row-header">
          <span className="settings-provider-name">OAuth client credentials</span>
          {configured ? (
            <span className="settings-badge settings-badge-on">
              Saved {credentials?.client_id_preview}
            </span>
          ) : (
            <span className="settings-badge settings-badge-off">Not set</span>
          )}
        </div>
        <div className="settings-row-controls">
          <input
            type="text"
            className="settings-input"
            placeholder={configured ? "Enter a new client ID to replace" : "Client ID"}
            value={clientId}
            onChange={(e) => setClientId(e.target.value)}
            disabled={busy !== null}
            autoComplete="off"
          />
        </div>
        <div className="settings-row-controls">
          <input
            type="password"
            className="settings-input"
            placeholder={
              credentials?.client_secret_configured
                ? "Enter a new client secret to replace"
                : "Client secret"
            }
            value={clientSecret}
            onChange={(e) => setClientSecret(e.target.value)}
            disabled={busy !== null}
            autoComplete="off"
          />
          <button
            type="button"
            className="settings-save-btn"
            onClick={handleSaveCredentials}
            disabled={busy !== null || (!clientId.trim() && !clientSecret.trim())}
          >
            {busy === "saving" ? "Saving..." : "Save"}
          </button>
        </div>
      </div>

      <div className="gmail-actions">
        <button
          type="button"
          className="settings-save-btn"
          onClick={handleConnect}
          disabled={!configured || busy !== null}
          title={configured ? "Authorize a Gmail account" : "Add the OAuth credentials first"}
        >
          {busy === "connecting" ? "Waiting for your browser..." : connected ? "Reconnect" : "Connect Gmail"}
        </button>
        {connected && (
          <button
            type="button"
            className="settings-clear-btn"
            onClick={handleDisconnect}
            disabled={busy !== null}
          >
            {busy === "disconnecting" ? "Disconnecting..." : "Disconnect"}
          </button>
        )}
      </div>

      {busy === "connecting" && (
        <p className="settings-hint">
          A Google sign-in page should have opened in your browser. Pick the account you want MJ to
          use and approve the access; this page will update when you're done.
        </p>
      )}
    </div>
  );
};
