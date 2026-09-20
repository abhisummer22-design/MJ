import { describe, it, expect, vi, afterEach } from "vitest";
import { MicrophoneError, describeMicrophoneProblem, openMicrophone } from "../services/microphone";

describe("describeMicrophoneProblem", () => {
  it.each([
    ["NotAllowedError", "denied", "Microphone blocked"],
    ["SecurityError", "denied", "Microphone blocked"],
    ["NotFoundError", "not-found", "No microphone found"],
    ["OverconstrainedError", "not-found", "No microphone found"],
    ["NotReadableError", "unavailable", "Microphone could not start"],
    ["AbortError", "unavailable", "Microphone could not start"],
    ["NotSupportedError", "unsupported", "Microphone not supported"],
  ])("reads %s as %s", (name, kind, label) => {
    const problem = describeMicrophoneProblem(new DOMException("the browser's words", name));

    expect(problem?.kind).toBe(kind);
    expect(problem?.label).toBe(label);
  });

  it("says what to try when the browser could not start the microphone: another app, or security software", () => {
    const problem = describeMicrophoneProblem(new DOMException("Could not start audio source", "NotReadableError"));

    expect(problem?.message).toBe("The microphone could not be started.");
    expect(problem?.hint).toContain("Another app may be using it");
    expect(problem?.hint).toContain("security software may be blocking it");
    expect(problem?.hint).toContain("msedgewebview2.exe");
  });

  it("says where to allow a microphone that is blocked", () => {
    const problem = describeMicrophoneProblem(new DOMException("Permission denied", "NotAllowedError"));

    expect(problem?.message).toBe("MJ is not allowed to use the microphone.");
    expect(problem?.hint).toContain("Privacy & security > Microphone");
    expect(problem?.hint).toContain("Let desktop apps access your microphone");
  });

  it("says where to enable a microphone that is missing", () => {
    const problem = describeMicrophoneProblem(new DOMException("Requested device not found", "NotFoundError"));

    expect(problem?.message).toBe("No microphone was found.");
    expect(problem?.hint).toContain("Sound");
  });

  it("keeps the browser's own wording as the detail", () => {
    const problem = describeMicrophoneProblem(new DOMException("Could not start audio source", "NotReadableError"));

    expect(problem?.detail).toBe("NotReadableError: Could not start audio source");
  });

  it("keeps just the name when the browser gave no words", () => {
    expect(describeMicrophoneProblem({ name: "NotReadableError", message: "" })?.detail).toBe("NotReadableError");
    expect(describeMicrophoneProblem({ name: "NotReadableError" })?.detail).toBe("NotReadableError");
  });

  it("reads a DOMException-shaped object as well, which does not always satisfy instanceof Error", () => {
    const shaped = { name: "NotAllowedError", message: "Permission denied" };

    expect(describeMicrophoneProblem(shaped)?.kind).toBe("denied");
  });

  it("is not one of the ways the microphone fails when it is anything else", () => {
    expect(describeMicrophoneProblem(new Error("Failed to connect to voice service"))).toBeNull();
    expect(describeMicrophoneProblem(new TypeError("cannot read properties of undefined"))).toBeNull();
    expect(describeMicrophoneProblem("NotReadableError")).toBeNull();
    expect(describeMicrophoneProblem({ name: 42 })).toBeNull();
    expect(describeMicrophoneProblem(null)).toBeNull();
    expect(describeMicrophoneProblem(undefined)).toBeNull();
  });
});

describe("openMicrophone", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("gives back the stream getUserMedia gives, asked for with the same constraints", async () => {
    const stream = { id: "stream" } as unknown as MediaStream;
    const getUserMedia = vi.fn().mockResolvedValue(stream);
    vi.stubGlobal("navigator", { ...navigator, mediaDevices: { getUserMedia } });
    const constraints = { audio: { channelCount: 1 } };

    await expect(openMicrophone(constraints)).resolves.toBe(stream);
    expect(getUserMedia).toHaveBeenCalledWith(constraints);
  });

  it("turns a refusal to start into a MicrophoneError that says what it means", async () => {
    const refusal = new DOMException("Could not start audio source", "NotReadableError");
    vi.stubGlobal("navigator", { ...navigator, mediaDevices: { getUserMedia: vi.fn().mockRejectedValue(refusal) } });

    const failure = await openMicrophone({ audio: true }).catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(MicrophoneError);
    expect(failure).toBeInstanceOf(Error);
    expect((failure as MicrophoneError).message).toBe("The microphone could not be started.");
    expect((failure as MicrophoneError).problem.kind).toBe("unavailable");
    expect((failure as MicrophoneError).problem.detail).toBe("NotReadableError: Could not start audio source");
  });

  it("lets any other failure through as it came", async () => {
    const original = new TypeError("something else went wrong");
    vi.stubGlobal("navigator", { ...navigator, mediaDevices: { getUserMedia: vi.fn().mockRejectedValue(original) } });

    await expect(openMicrophone({ audio: true })).rejects.toBe(original);
  });

  it("says the window cannot use a microphone when there is no media API at all", async () => {
    vi.stubGlobal("navigator", { ...navigator, mediaDevices: undefined });

    const failure = await openMicrophone({ audio: true }).catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(MicrophoneError);
    expect((failure as MicrophoneError).problem.kind).toBe("unsupported");
    expect((failure as MicrophoneError).problem.message).toBe("This window cannot use a microphone.");
  });
});
