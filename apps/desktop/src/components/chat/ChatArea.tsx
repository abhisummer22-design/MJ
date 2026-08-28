import React, { useEffect, useRef } from "react";
import type { ChatMessage } from "../../types/api";
import { MessageBubble } from "./MessageBubble";
import { LoadingState } from "../common/LoadingState";

interface ChatAreaProps {
  messages: ChatMessage[];
  isLoading: boolean;
}

export const ChatArea: React.FC<ChatAreaProps> = ({ messages, isLoading }) => {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isLoading]);

  return (
    <div className="chat-area">
      {messages.length === 0 ? (
        <div className="empty-state">
          <div className="empty-icon">🤖</div>
          <h2>Welcome to MJ</h2>
          <p className="empty-subtitle">
            Voice-First AI Operating Assistant for Windows 10/11
          </p>
          <div className="empty-card">
            <h3>Phase 0 / Step 0.3 Foundation</h3>
            <p>
              Desktop UI is connected to the Python FastAPI backend.
              Send a test message below to verify client-to-engine communication.
            </p>
          </div>
        </div>
      ) : (
        <div className="messages-list">
          {messages.map((msg) => (
            <MessageBubble key={msg.id} message={msg} />
          ))}
          {isLoading && <LoadingState label="MJ is processing..." />}
          <div ref={bottomRef} />
        </div>
      )}
    </div>
  );
};
