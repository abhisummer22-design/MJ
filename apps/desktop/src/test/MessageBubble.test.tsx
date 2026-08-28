import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { MessageBubble } from "../components/chat/MessageBubble";
import type { ChatMessage } from "../types/api";

describe("MessageBubble Component", () => {
  it("renders user message correctly", () => {
    const userMsg: ChatMessage = {
      id: "1",
      role: "user",
      content: "Hello MJ",
      createdAt: "10:00 AM",
    };

    render(<MessageBubble message={userMsg} />);
    expect(screen.getByText("Hello MJ")).toBeInTheDocument();
    expect(screen.getByText("You")).toBeInTheDocument();
    expect(screen.getByText("10:00 AM")).toBeInTheDocument();
  });

  it("renders assistant message correctly", () => {
    const assistantMsg: ChatMessage = {
      id: "2",
      role: "assistant",
      content: "Hello, I am MJ!",
      createdAt: "10:01 AM",
    };

    render(<MessageBubble message={assistantMsg} />);
    expect(screen.getByText("Hello, I am MJ!")).toBeInTheDocument();
    expect(screen.getByText("MJ")).toBeInTheDocument();
  });

  it("renders system message correctly", () => {
    const systemMsg: ChatMessage = {
      id: "3",
      role: "system",
      content: "System notice: backend connected",
      createdAt: "10:02 AM",
    };

    render(<MessageBubble message={systemMsg} />);
    expect(screen.getByText("System notice: backend connected")).toBeInTheDocument();
    expect(screen.getByText("System")).toBeInTheDocument();
  });
});
