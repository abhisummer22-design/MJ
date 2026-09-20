import React, { useEffect, useMemo } from "react";
import { useVoice } from "../../hooks/useVoice";

interface VoicePanelProps {
  open: boolean;
  onClose: () => void;
}

const STATUS_LABELS: Record<string, string> = {
  idle: "Idle",
  connecting: "Connecting...",
  listening: "Listening",
  speaking: "Speaking",
  processing: "Processing",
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

  const isSpeaking = Boolean(assistantTranscript && !userTranscript);
  const isProcessing = Boolean(toolStatus && toolStatus.phase === "started");

  const effectiveStatus = useMemo(() => {
    if (error) return "error";
    if (isProcessing) return "processing";
    if (isSpeaking) return "speaking";
    return status;
  }, [error, isProcessing, isSpeaking, status]);

  if (!open) {
    return null;
  }

  return (
    <div
      className="voice-inline-panel"
      role="region"
      aria-label="Voice conversation"
      data-testid="voice-inline-panel"
    >
      <div className="voice-card voice-inline-card">
        <div className="voice-header voice-inline-header">
          <div className="voice-title-group">
            <span className="voice-live-dot" aria-hidden="true" />
            <h2 id="voice-title" className="voice-title">
              Voice
            </h2>
            <span className="voice-device-badge">16kHz PCM</span>
          </div>
          <button
            type="button"
            className="settings-close-btn voice-close-btn"
            onClick={handleClose}
            aria-label="Close voice mode"
            title="Exit voice mode"
          >
            ×
          </button>
        </div>

        <div className="voice-body voice-inline-body">
          <div className="voice-status-bar">
            <div className={`voice-status-badge voice-status-${effectiveStatus}`}>
              <span className="voice-status-dot" />
              {STATUS_LABELS[effectiveStatus] || effectiveStatus}
            </div>

            <div className="voice-waveform" aria-hidden="true">
              <span className={`waveform-bar bar-1 ${effectiveStatus === "listening" || effectiveStatus === "speaking" ? "active" : ""}`} />
              <span className={`waveform-bar bar-2 ${effectiveStatus === "listening" || effectiveStatus === "speaking" ? "active" : ""}`} />
              <span className={`waveform-bar bar-3 ${effectiveStatus === "listening" || effectiveStatus === "speaking" ? "active" : ""}`} />
              <span className={`waveform-bar bar-4 ${effectiveStatus === "listening" || effectiveStatus === "speaking" ? "active" : ""}`} />
              <span className={`waveform-bar bar-5 ${effectiveStatus === "listening" || effectiveStatus === "speaking" ? "active" : ""}`} />
            </div>
          </div>

          <div className="voice-mic-indicator">
            <span className="voice-mic-icon">🎙</span>
            <span className="voice-mic-text">
              {effectiveStatus === "listening"
                ? "Microphone listening (Gemini Live link active)"
                : effectiveStatus === "connecting"
                ? "Connecting audio stream..."
                : effectiveStatus === "speaking"
                ? "MJ speaking live reply"
                : effectiveStatus === "processing"
                ? "Executing voice task..."
                : error
                ? error.label
                : "Voice standby"}
            </span>
          </div>

          {error && (
            <div className="voice-error-container">
              <div className="settings-error voice-inline-error" role="alert">
                <span className="voice-error-message">{error.message}</span>
                {error.hint && <span className="voice-error-hint">{error.hint}</span>}
                {error.detail && <span className="voice-error-detail">{error.detail}</span>}
              </div>
              <button
                type="button"
                className="voice-retry-btn"
                onClick={start}
                aria-label="Retry voice connection"
              >
                {error.kind === "microphone" ? "↻ Retry Microphone" : "↻ Retry"}
              </button>
            </div>
          )}

          {toolStatus && (
            <div className="voice-tool-status">
              {toolStatus.phase === "started" ? "Running: " : "Done: "}
              <span className="tool-tag">{toolStatus.tool}</span>
              {toolStatus.summary && <span className="voice-tool-summary"> - {toolStatus.summary}</span>}
            </div>
          )}

          <div className="voice-transcript voice-inline-transcript">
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
              <p className="voice-transcript-hint">Speak now, MJ is listening...</p>
            )}
            {!userTranscript && !assistantTranscript && status === "connecting" && (
              <p className="voice-transcript-hint">Initializing voice link...</p>
            )}
          </div>

          <button
            type="button"
            className="voice-end-btn"
            onClick={handleClose}
          >
            End Conversation
          </button>
        </div>
      </div>
    </div>
  );
};

