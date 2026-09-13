import { describe, it, expect } from "vitest";
import { detectLocalCommand } from "../utils/commandRouter";

describe("commandRouter: detectLocalCommand", () => {
  it("detects standard 'clear chat' commands", () => {
    expect(detectLocalCommand("clear chat")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("clear chat history")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("clear conversation")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("clear messages")).toBe("CLEAR_CHAT");
  });

  it("detects case variations", () => {
    expect(detectLocalCommand("Clear Chat")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("CLEAR CHAT")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("Clear Chat History")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("CLEAR CONVERSATION")).toBe("CLEAR_CHAT");
  });

  it("detects delete synonyms", () => {
    expect(detectLocalCommand("delete chat")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("delete chat history")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("delete conversation")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("clean chat")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("reset chat")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("erase chat")).toBe("CLEAR_CHAT");
  });

  it("detects slash commands and polite variants", () => {
    expect(detectLocalCommand("/clear")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("/clear-chat")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("please clear chat")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("clear chat please")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("chat clear karo")).toBe("CLEAR_CHAT");
    expect(detectLocalCommand("chat delete karo")).toBe("CLEAR_CHAT");
  });

  it("returns null for normal chat and AI prompts", () => {
    expect(detectLocalCommand("Hello MJ")).toBeNull();
    expect(detectLocalCommand("What is quantum computing?")).toBeNull();
    expect(detectLocalCommand("What is clear chat?")).toBeNull();
    expect(detectLocalCommand("Why did you clear chat?")).toBeNull();
    expect(detectLocalCommand("delete file test.txt")).toBeNull();
    expect(detectLocalCommand("")).toBeNull();
  });
});
