import React, { useState } from "react";

interface InputBarProps {
  onSendMessage: (content: string) => void;
  onInterrupt?: () => void;
  disabled?: boolean;
  isLoading?: boolean;
  placeholder?: string;
}

export const InputBar: React.FC<InputBarProps> = ({
  onSendMessage,
  onInterrupt,
  disabled = false,
  isLoading = false,
  placeholder = "Type a message...",
}) => {
  const [text, setText] = useState("");

  const handleSend = () => {
    const trimmed = text.trim();
    if (!trimmed || disabled || isLoading) return;

    onSendMessage(trimmed);
    setText("");
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const isSendDisabled = disabled || isLoading || !text.trim();

  return (
    <div className="input-bar-container">
      <div className="input-wrapper">
        <input
          type="text"
          className="chat-input"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          disabled={disabled || isLoading}
          aria-label="Message input"
        />
        {isLoading && onInterrupt ? (
          <button type="button" className="stop-button" onClick={onInterrupt} aria-label="Stop responding">
            Stop
          </button>
        ) : (
          <button
            type="button"
            className="send-button"
            onClick={handleSend}
            disabled={isSendDisabled}
            aria-label="Send message"
          >
            {isLoading ? "Sending..." : "Send"}
          </button>
        )}
      </div>
    </div>
  );
};
