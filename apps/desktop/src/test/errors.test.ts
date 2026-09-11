import { describe, it, expect } from "vitest";
import { getErrorMessage } from "../utils/errors";

describe("getErrorMessage", () => {
  it("reads the message off a real Error", () => {
    expect(getErrorMessage(new Error("boom"), "fallback")).toBe("boom");
  });

  it("reads .message off a DOMException-shaped rejection, which does not always satisfy instanceof Error", () => {
    const fakeDomException = { name: "NotAllowedError", message: "Permission denied" };
    expect(getErrorMessage(fakeDomException, "fallback")).toBe("Permission denied");
  });

  it("falls back when the thrown value carries no message", () => {
    expect(getErrorMessage("just a string", "fallback")).toBe("fallback");
    expect(getErrorMessage(null, "fallback")).toBe("fallback");
    expect(getErrorMessage(undefined, "fallback")).toBe("fallback");
    expect(getErrorMessage({ code: 42 }, "fallback")).toBe("fallback");
  });

  it("falls back when .message exists but is not a string", () => {
    expect(getErrorMessage({ message: 404 }, "fallback")).toBe("fallback");
  });
});
