import React, { useState } from "react";
import type { ConfirmationItem } from "../../types/api";
import { api, isNoLongerWaiting } from "../../services/api";
import { useChatStore } from "../../state/chatStore";
import { getErrorMessage } from "../../utils/errors";

interface ConfirmationModalProps {
  confirmations: ConfirmationItem[];
}

export const ConfirmationModal: React.FC<ConfirmationModalProps> = ({ confirmations }) => {
  const removeConfirmation = useChatStore((s) => s.removeConfirmation);
  const [submittingId, setSubmittingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  if (!confirmations || confirmations.length === 0) {
    return null;
  }

  // Display the first pending confirmation in the queue
  const current = confirmations[0];

  // A question the engine says is no longer waiting (it ran out of time, or was answered elsewhere) cannot be
  // answered any more. Keeping its window open would leave a dialog over the whole app that no button can close.
  const handleFailure = (err: unknown, fallback: string) => {
    if (isNoLongerWaiting(err)) {
      removeConfirmation(current.confirmation_id);
      return;
    }
    setActionError(getErrorMessage(err, fallback));
  };

  const handleApprove = async () => {
    try {
      setSubmittingId(current.confirmation_id);
      setActionError(null);
      await api.approveConfirmation(current.confirmation_id);
      removeConfirmation(current.confirmation_id);
    } catch (err) {
      handleFailure(err, "Failed to approve action.");
    } finally {
      setSubmittingId(null);
    }
  };

  const handleReject = async () => {
    try {
      setSubmittingId(current.confirmation_id);
      setActionError(null);
      await api.rejectConfirmation(current.confirmation_id);
      removeConfirmation(current.confirmation_id);
    } catch (err) {
      handleFailure(err, "Failed to reject action.");
    } finally {
      setSubmittingId(null);
    }
  };

  const getRiskBadgeClass = (level: string) => {
    switch (level.toUpperCase()) {
      case "CRITICAL":
        return "badge-critical";
      case "HIGH":
        return "badge-high";
      case "MEDIUM":
        return "badge-medium";
      default:
        return "badge-low";
    }
  };

  const isBusy = submittingId === current.confirmation_id;

  return (
    <div className="confirmation-overlay" role="dialog" aria-modal="true" aria-labelledby="confirmation-title">
      <div className="confirmation-card">
        <div className="confirmation-header">
          <div className="confirmation-title-wrap">
            <span className="confirmation-icon">⚠️</span>
            <h2 id="confirmation-title" className="confirmation-title">
              {current.title || "Action Confirmation Required"}
            </h2>
          </div>
          <span className={`risk-badge ${getRiskBadgeClass(current.risk_level)}`}>
            {current.risk_level} RISK
          </span>
        </div>

        <div className="confirmation-body">
          <div className="confirmation-tool-info">
            <span className="tool-tag">{current.tool_name}</span>
            {current.target && (
              <span className="target-tag" title={current.target}>
                Target: {current.target}
              </span>
            )}
          </div>

          <p className="confirmation-description">{current.description}</p>

          {current.arguments_summary && Object.keys(current.arguments_summary).length > 0 && (
            <div className="confirmation-args">
              <span className="args-label">Parameters:</span>
              <pre className="args-json">
                {JSON.stringify(current.arguments_summary, null, 2)}
              </pre>
            </div>
          )}

          {actionError && <div className="confirmation-error">{actionError}</div>}
        </div>

        <div className="confirmation-actions">
          <button
            type="button"
            className="btn-reject"
            onClick={handleReject}
            disabled={isBusy}
          >
            {isBusy ? "Processing..." : "Reject Action"}
          </button>
          <button
            type="button"
            className="btn-approve"
            onClick={handleApprove}
            disabled={isBusy}
            autoFocus
          >
            {isBusy ? "Authorizing..." : "Approve & Execute"}
          </button>
        </div>
      </div>
    </div>
  );
};
