import { render, screen, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { InputBar } from "../components/chat/InputBar";

describe("InputBar Component", () => {
  it("renders input field and send button", () => {
    render(<InputBar onSendMessage={vi.fn()} />);
    expect(screen.getByPlaceholderText("Type a message...")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send message" })).toBeInTheDocument();
  });

  it("swaps send for a stop button while MJ is responding", () => {
    const handleInterrupt = vi.fn();
    render(<InputBar onSendMessage={vi.fn()} onInterrupt={handleInterrupt} isLoading />);

    expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
    const stopBtn = screen.getByRole("button", { name: "Stop responding" });

    fireEvent.click(stopBtn);
    expect(handleInterrupt).toHaveBeenCalledTimes(1);
  });

  it("keeps the send button when idle even if onInterrupt is provided", () => {
    render(<InputBar onSendMessage={vi.fn()} onInterrupt={vi.fn()} />);

    expect(screen.getByRole("button", { name: "Send message" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Stop responding" })).toBeNull();
  });

  it("disables send button when input is empty", () => {
    render(<InputBar onSendMessage={vi.fn()} />);
    const sendBtn = screen.getByRole("button", { name: "Send message" });
    expect(sendBtn).toBeDisabled();
  });

  it("enables send button when text is entered and sends on click", () => {
    const handleSend = vi.fn();
    render(<InputBar onSendMessage={handleSend} />);

    const input = screen.getByPlaceholderText("Type a message...");
    const sendBtn = screen.getByRole("button", { name: "Send message" });

    fireEvent.change(input, { target: { value: "Hello assistant" } });
    expect(sendBtn).not.toBeDisabled();

    fireEvent.click(sendBtn);
    expect(handleSend).toHaveBeenCalledTimes(1);
    expect(handleSend).toHaveBeenCalledWith("Hello assistant");

    // Input should be cleared
    expect(input).toHaveValue("");
  });

  it("sends message on Enter key press", () => {
    const handleSend = vi.fn();
    render(<InputBar onSendMessage={handleSend} />);

    const input = screen.getByPlaceholderText("Type a message...");
    fireEvent.change(input, { target: { value: "Enter message" } });
    fireEvent.keyDown(input, { key: "Enter", code: "Enter" });

    expect(handleSend).toHaveBeenCalledTimes(1);
    expect(handleSend).toHaveBeenCalledWith("Enter message");
  });

  it("does not send message when input is only whitespace", () => {
    const handleSend = vi.fn();
    render(<InputBar onSendMessage={handleSend} />);

    const input = screen.getByPlaceholderText("Type a message...");
    fireEvent.change(input, { target: { value: "   " } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(handleSend).not.toHaveBeenCalled();
  });

  it("disables input and button when isLoading is true", () => {
    render(<InputBar onSendMessage={vi.fn()} isLoading={true} />);

    const input = screen.getByPlaceholderText("Type a message...");
    const sendBtn = screen.getByRole("button", { name: "Send message" });

    expect(input).toBeDisabled();
    expect(sendBtn).toBeDisabled();
    expect(sendBtn).toHaveTextContent("Sending...");
  });
});
