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
  const getStatusConfig = () => {
    switch (status) {
      case "CONNECTED":
        return {
          label: "Connected",
          colorClass: "status-connected",
          dotColor: "#10b981",
        };
      case "CONNECTING":
        return {
          label: "Connecting",
          colorClass: "status-connecting",
          dotColor: "#f59e0b",
        };
      case "DISCONNECTED":
        return {
          label: "Offline",
          colorClass: "status-disconnected",
          dotColor: "#ef4444",
        };
      case "ERROR":
        return {
          label: "Error",
          colorClass: "status-error",
          dotColor: "#ef4444",
        };
    }
  };

  const config = getStatusConfig();

  return (
    <div className="status-indicator-container">
      <div className={`status-badge ${config.colorClass}`} title={backendInfo ? `${backendInfo.service} (${backendInfo.environment})` : "Backend Engine"}>
        <span className="status-dot" style={{ backgroundColor: config.dotColor }} />
        <span className="status-text">{config.label}</span>
      </div>
      {backendInfo && (
        <span className="status-meta">
          {backendInfo.environment}
        </span>
      )}
      {onRefresh && (
        <button
          className="refresh-btn"
          onClick={onRefresh}
          title="Retry backend connection"
          aria-label="Refresh connection"
        >
          ↻
        </button>
      )}
    </div>
  );
};
