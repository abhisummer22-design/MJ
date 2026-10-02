import React, { useEffect, useState } from "react";
import type { ConfirmationItem } from "../../types/api";
import { api, isNoLongerWaiting } from "../../services/api";
import { useChatStore } from "../../state/chatStore";
import { getErrorMessage } from "../../utils/errors";

interface ConfirmationModalProps {
  confirmations: ConfirmationItem[];
}

/** A failure, and the question it belongs to. */
interface ActionError {
  confirmationId: string;
  message: string;
}

/**
 * Which failure, if any, the dialog shows for the question on screen.
 *
 * A failure is about one answer the person gave, so it belongs to one question. Anything else on
 * display - an offline engine reported against a folder creation, next to a delete-file question -
 * is telling them about something they did not just do.
 */
export function errorForQuestion(error: ActionError | null, confirmationId: string | null): string | null {
  return error !== null && error.confirmationId === confirmationId ? error.message : null;
}

export const ConfirmationModal: React.FC<ConfirmationModalProps> = ({ confirmations }) => {
  const removeConfirmation = useChatStore((s) => s.removeConfirmation);
  const addMessage = useChatStore((s) => s.addMessage);
  const [submittingId, setSubmittingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<ActionError | null>(null);

  // Display the first pending confirmation in the queue
  const current = confirmations && confirmations.length > 0 ? confirmations[0] : null;
  const currentId = current ? current.confirmation_id : null;

  // A failure belongs to the question it happened on, and to no other. The next question arrives by
  // rerender of this same component - when the engine resolves one, or the waiting list is re-read -
  // so a person who lost the connection while approving a folder creation used to be told they were
  // still offline once they reached a delete-file question. The keying above handles that; this puts
  // the failure away as the question changes, so a queue that cycles back round to a question does
  // not resurrect a complaint about an attempt on it that is long over.
  useEffect(() => {
    setActionError(null);
  }, [currentId]);

  // A question the engine says is no longer waiting (it ran out of time, or was answered elsewhere) cannot be
  // answered any more. Keeping its window open would leave a dialog over the whole app that no button can close.
  const handleFailure = (err: unknown, fallback: string) => {
    if (isNoLongerWaiting(err)) {
      const message = getErrorMessage(err, "That question can no longer be answered.");
      removeConfirmation(currentId as string);
      // The window is going, so this is the only place left to say why the answer the person just gave
      // was not acted on. The engine sends a reason for exactly this case - it commits the expiry
      // before raising the 400 so the mark sticks, with a note that the person is owed an explanation
      // whatever the age of the question - and the app used to throw the reason away.
      addMessage("system", message);
      return;
    }
    setActionError({ confirmationId: currentId as string, message: getErrorMessage(err, fallback) });
  };

  if (!current) {
    return null;
  }

  // Only ever shown against the question that produced it.
  const shownError = errorForQuestion(actionError, currentId);

  const handleApprove = async () => {
    try {
      setSubmittingId(currentId);
      setActionError(null);
      await api.approveConfirmation(currentId as string);
      removeConfirmation(currentId as string);
    } catch (err) {
      handleFailure(err, "Failed to approve action.");
    } finally {
      setSubmittingId(null);
    }
  };

  const handleReject = async () => {
    try {
      setSubmittingId(currentId);
      setActionError(null);
      await api.rejectConfirmation(currentId as string);
      removeConfirmation(currentId as string);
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

          {shownError && <div className="confirmation-error">{shownError}</div>}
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
