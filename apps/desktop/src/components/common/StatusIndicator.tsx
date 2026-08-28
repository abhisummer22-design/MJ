import React from "react";
import type { ConnectionStatus, BackendStatusResponse } from "../../types/api";

interface StatusIndicatorProps {
  status: ConnectionStatus;
  backendInfo?: BackendStatusResponse | null;
  onRefresh?: () => void;
}

export const StatusIndicator: React.FC<StatusIndicatorProps> = ({
  status,
  backendInfo,
  onRefresh,
}) => {
  const getBackendStatusConfig = () => {
    switch (status) {
      case "CONNECTED":
        return {
          label: "Engine Online",
          colorClass: "status-connected",
          dotColor: "#10b981",
        };
      case "CONNECTING":
        return {
          label: "Connecting...",
          colorClass: "status-connecting",
          dotColor: "#f59e0b",
        };
      case "DISCONNECTED":
        return {
          label: "Engine Offline",
          colorClass: "status-disconnected",
          dotColor: "#ef4444",
        };
      case "ERROR":
        return {
          label: "Engine Error",
          colorClass: "status-error",
          dotColor: "#ef4444",
        };
    }
  };

  const backendConfig = getBackendStatusConfig();
  const isAiOnline = Boolean(backendInfo?.ai_configured && backendInfo?.ai_reachable);

  return (
    <div className="status-indicator-container">
      {/* Backend Engine Status Badge */}
      <div
        className={`status-badge ${backendConfig.colorClass}`}
        title={backendInfo ? `${backendInfo.service} (${backendInfo.environment})` : "Backend Engine"}
      >
        <span className="status-dot" style={{ backgroundColor: backendConfig.dotColor }} />
        <span className="status-text">{backendConfig.label}</span>
      </div>

      {/* AI Provider Status Badge */}
      {status === "CONNECTED" && backendInfo && (
        <div
          className={`status-badge ${isAiOnline ? "status-ai-online" : "status-ai-offline"}`}
          title={
            backendInfo.ai_configured
              ? isAiOnline
                ? "Self-hosted AI model reachable via Tailscale"
                : "AI configured but unreachable. Verify Tailscale/server."
              : "AI provider not configured"
          }
        >
          <span
            className="status-dot"
            style={{ backgroundColor: isAiOnline ? "#38bdf8" : "#f59e0b" }}
          />
          <span className="status-text">{isAiOnline ? "AI Online" : "AI Offline"}</span>
        </div>
      )}

      {onRefresh && (
        <button
          className="refresh-btn"
          onClick={onRefresh}
          title="Refresh backend & AI connection status"
          aria-label="Refresh connection"
        >
          ↻
        </button>
      )}
    </div>
  );
};
