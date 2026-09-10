import React from "react";
import type { ConnectionStatus, BackendStatusResponse } from "../../types/api";
import { StatusIndicator } from "../common/StatusIndicator";
import { ErrorBanner } from "../common/ErrorBanner";

interface AppShellProps {
  connectionStatus: ConnectionStatus;
  backendInfo: BackendStatusResponse | null;
  lastError: string | null;
  onRefreshStatus: () => void;
  onDismissError: () => void;
  onOpenSettings: () => void;
  onOpenVoice: () => void;
  onOpenLogs: () => void;
  onOpenMemory: () => void;
  onOpenDashboard: () => void;
  wakeListening?: boolean;
  children: React.ReactNode;
  footer: React.ReactNode;
}

export const AppShell: React.FC<AppShellProps> = ({
  connectionStatus,
  backendInfo,
  lastError,
  onRefreshStatus,
  onDismissError,
  onOpenSettings,
  onOpenVoice,
  onOpenLogs,
  onOpenMemory,
  onOpenDashboard,
  wakeListening = false,
  children,
  footer,
}) => {
  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="header-left">
          <h1 className="app-title">MJ</h1>
          <span className="app-badge">Assistant</span>
        </div>
        <div className="header-right">
          <StatusIndicator
            status={connectionStatus}
            backendInfo={backendInfo}
            onRefresh={onRefreshStatus}
          />
          {wakeListening && (
            <span className="wake-indicator" title="Listening for the wake word">
              <span className="wake-dot" />
              Listening
            </span>
          )}
          <button
            type="button"
            className="dashboard-open-btn"
            onClick={onOpenDashboard}
            title="Activity dashboard (Ctrl+Shift+D)"
            aria-label="Open activity dashboard"
          >
            {/* Not a ring glyph: at 24px "◎" was near-indistinguishable from the refresh
                button's "↻" sitting right beside it, which is a real way to click the
                wrong thing and conclude the dashboard is broken. */}
            ▦
          </button>
          <button
            type="button"
            className="voice-open-btn"
            onClick={onOpenVoice}
            title="Start voice conversation"
            aria-label="Start voice conversation"
          >
            🎙
          </button>
          <button
            type="button"
            className="memory-open-btn"
            onClick={onOpenMemory}
            title="What MJ remembers"
            aria-label="Open memories"
          >
            🧠
          </button>
          <button
            type="button"
            className="logs-open-btn"
            onClick={onOpenLogs}
            title="Engine logs"
            aria-label="Open engine logs"
          >
            ▤
          </button>
          <button
            type="button"
            className="settings-open-btn"
            onClick={onOpenSettings}
            title="AI provider settings"
            aria-label="Open AI provider settings"
          >
            ⚙
          </button>
        </div>
      </header>

      <ErrorBanner
        message={lastError}
        onDismiss={onDismissError}
        onRetry={onRefreshStatus}
      />

      <main className="app-content">{children}</main>

      <footer className="app-footer">{footer}</footer>
    </div>
  );
};
