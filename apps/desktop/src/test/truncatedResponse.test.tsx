/**
 * Regression tests for MJ-BUG-002 (client side).
 *
 * A response the provider cut off at the token budget must not be presented as a normal,
 * finished answer. The engine flags it on RESPONSE_COMPLETE and the bubble says so.
 */

import { render, screen } from "@testing-library/react";
import { describe, it, expect, beforeEach } from "vitest";
import { MessageBubble } from "../components/chat/MessageBubble";
import { useChatStore } from "../state/chatStore";
import type { ChatMessage } from "../types/api";

const TRUNCATION_NOTICE = /cut short at the length limit/i;

describe("Truncated response handling", () => {
  beforeEach(() => {
    useChatStore.getState().clearMessages();
  });

  it("shows no truncation notice for a complete response", () => {
    const message: ChatMessage = {
      id: "m1",
      role: "assistant",
      content: "Chrome control abhi connected nahi hai.",
      createdAt: "10:00 AM",
    };

    render(<MessageBubble message={message} />);
    expect(screen.getByText("Chrome control abhi connected nahi hai.")).toBeInTheDocument();
    expect(screen.queryByText(TRUNCATION_NOTICE)).not.toBeInTheDocument();
  });

  it("marks a truncated response so the fragment is not read as a finished answer", () => {
    const message: ChatMessage = {
      id: "m2",
      role: "assistant",
      content: "1. **फ",
      createdAt: "10:01 AM",
      truncated: true,
    };

    render(<MessageBubble message={message} />);
    expect(screen.getByText(TRUNCATION_NOTICE)).toBeInTheDocument();
  });

  it("preserves accumulated text and records truncation when the stream finishes short", () => {
    const store = useChatStore.getState();
    store.startStreamingAssistantMessage("req-1");
    store.appendStreamingDelta("req-1", "D drive par folder ");
    store.appendStreamingDelta("req-1", "banane ka tool");
    store.finishStreaming("req-1", true);

    const message = useChatStore.getState().messages.find((m) => m.id === "req-1");
    expect(message?.content).toBe("D drive par folder banane ka tool");
    expect(message?.truncated).toBe(true);
    expect(message?.isStreaming).toBe(false);
  });

  it("leaves a normally completed stream unflagged", () => {
    const store = useChatStore.getState();
    store.startStreamingAssistantMessage("req-2");
    store.appendStreamingDelta("req-2", "Main MJ hoon.");
    store.finishStreaming("req-2");

    const message = useChatStore.getState().messages.find((m) => m.id === "req-2");
    expect(message?.content).toBe("Main MJ hoon.");
    expect(message?.truncated).toBe(false);
  });
});
