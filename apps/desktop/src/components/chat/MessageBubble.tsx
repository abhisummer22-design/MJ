import React from "react";
import type { ChatMessage } from "../../types/api";

interface MessageBubbleProps {
  message: ChatMessage;
}

export const MessageBubble: React.FC<MessageBubbleProps> = ({ message }) => {
  const isUser = message.role === "user";
  const isSystem = message.role === "system";

  const bubbleClass = isUser
    ? "message-bubble user"
    : isSystem
      ? "message-bubble system"
      : "message-bubble assistant";

  return (
    <div className={`message-row ${message.role}`}>
      <div className={bubbleClass}>
        <div className="message-header">
          <span className="message-role">
            {isUser ? "You" : isSystem ? "System" : "MJ"}
          </span>
          <span className="message-time">{message.createdAt}</span>
        </div>
        <div className="message-content">{message.content}</div>
        {message.truncated && (
          <div className="message-truncated-notice" role="status">
            This response was cut short at the length limit.
          </div>
        )}
      </div>
    </div>
  );
};
