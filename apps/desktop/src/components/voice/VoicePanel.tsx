import React, { useEffect } from "react";
import { useVoice } from "../../hooks/useVoice";

interface VoicePanelProps {
  open: boolean;
  onClose: () => void;
}

const STATUS_LABELS: Record<string, string> = {
  idle: "Idle",
  connecting: "Connecting...",
  listening: "Listening",
  error: "Error",
};

export const VoicePanel: React.FC<VoicePanelProps> = ({ open, onClose }) => {
  const { status, userTranscript, assistantTranscript, toolStatus, error, start, stop } = useVoice();

  useEffect(() => {
    if (open) {
      start();
    } else {
      stop();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const handleClose = () => {
    stop();
    onClose();
  };

  if (!open) {
    return null;
  }

  return (
    <div className="voice-overlay" role="dialog" aria-modal="true" aria-labelledby="voice-title">
      <div className="voice-card">
        <div className="voice-header">
          <h2 id="voice-title" className="voice-title">
            Voice
          </h2>
          <button type="button" className="settings-close-btn" onClick={handleClose} aria-label="End voice conversation">
            ×
          </button>
        </div>

        <div className="voice-body">
          <div className={`voice-status-badge voice-status-${status}`}>
            <span className="voice-status-dot" />
            {STATUS_LABELS[status] || status}
          </div>

          {error && <div className="settings-error">{error}</div>}

          {toolStatus && (
            <div className="voice-tool-status">
              {toolStatus.phase === "started" ? "Running: " : "Done: "}
              <span className="tool-tag">{toolStatus.tool}</span>
              {toolStatus.summary && <span className="voice-tool-summary"> - {toolStatus.summary}</span>}
            </div>
          )}

          <div className="voice-transcript">
            {userTranscript && (
              <p className="voice-transcript-line voice-transcript-user">
                <strong>You:</strong> {userTranscript}
              </p>
            )}
            {assistantTranscript && (
              <p className="voice-transcript-line voice-transcript-assistant">
                <strong>MJ:</strong> {assistantTranscript}
              </p>
            )}
            {!userTranscript && !assistantTranscript && status === "listening" && (
              <p className="voice-transcript-hint">Bolo, main sun raha hoon...</p>
            )}
          </div>

          <button type="button" className="voice-end-btn" onClick={handleClose}>
            End Conversation
          </button>
        </div>
      </div>
    </div>
  );
};
