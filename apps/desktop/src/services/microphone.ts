/**
 * Opens the microphone, and says what went wrong in words a person can act on when it cannot be opened.
 *
 * getUserMedia rejects with a DOMException whose `name` is the only dependable part. Its `message` is the browser's own
 * wording ("Could not start audio source"), which tells nobody what to do about it, and it is the same wording whether
 * another app holds the microphone, the driver failed, or security software silently refused. So the reason is worked out
 * from the name, and the browser's wording is kept as a detail for whoever has to look into it.
 */

export type MicrophoneProblemKind = "denied" | "not-found" | "unavailable" | "unsupported";

export interface MicrophoneProblem {
  kind: MicrophoneProblemKind;
  /** Short, for a status line. */
  label: string;
  /** What happened, in one sentence. */
  message: string;
  /** What the person can do about it. */
  hint: string;
  /** The browser's own wording, e.g. "NotReadableError: Could not start audio source". */
  detail: string;
}

const WORDS: Record<MicrophoneProblemKind, Pick<MicrophoneProblem, "label" | "message" | "hint">> = {
  denied: {
    label: "Microphone blocked",
    message: "MJ is not allowed to use the microphone.",
    hint:
      'Allow it when MJ asks, and check Windows Settings > Privacy & security > Microphone: "Let desktop apps access your ' +
      'microphone" has to be on. Then retry.',
  },
  "not-found": {
    label: "No microphone found",
    message: "No microphone was found.",
    hint: "Plug one in, or enable it in Windows Settings > System > Sound > Input, then retry.",
  },
  unavailable: {
    label: "Microphone could not start",
    message: "The microphone could not be started.",
    hint:
      "Another app may be using it, or security software may be blocking it. On a PC with antivirus or endpoint " +
      "protection, allow msedgewebview2.exe (the Microsoft WebView2 runtime MJ listens through) to use the microphone.",
  },
  unsupported: {
    label: "Microphone not supported",
    message: "This window cannot use a microphone.",
    hint: "Voice mode needs the MJ desktop app, or a page opened over https or from localhost.",
  },
};

const KIND_BY_ERROR_NAME: Record<string, MicrophoneProblemKind> = {
  NotAllowedError: "denied",
  SecurityError: "denied",
  NotFoundError: "not-found",
  OverconstrainedError: "not-found",
  NotReadableError: "unavailable",
  AbortError: "unavailable",
  NotSupportedError: "unsupported",
};

function problemOf(kind: MicrophoneProblemKind, detail: string): MicrophoneProblem {
  return { kind, ...WORDS[kind], detail };
}

/** What a getUserMedia rejection means, or null if it is not one of the ways the microphone can fail to open. */
export function describeMicrophoneProblem(error: unknown): MicrophoneProblem | null {
  if (!error || typeof error !== "object") return null;
  const { name, message } = error as { name?: unknown; message?: unknown };
  if (typeof name !== "string") return null;
  const kind = KIND_BY_ERROR_NAME[name];
  if (!kind) return null;
  return problemOf(kind, typeof message === "string" && message ? `${name}: ${message}` : name);
}

/** A failure to open the microphone, carrying what it means and what to do. Anything else is thrown as it came. */
export class MicrophoneError extends Error {
  readonly problem: MicrophoneProblem;

  constructor(problem: MicrophoneProblem) {
    super(problem.message);
    this.name = "MicrophoneError";
    this.problem = problem;
  }
}

/** getUserMedia, but a failure to open the microphone comes back as a MicrophoneError. */
export async function openMicrophone(constraints: MediaStreamConstraints): Promise<MediaStream> {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new MicrophoneError(problemOf("unsupported", "navigator.mediaDevices is not available"));
  }
  try {
    return await navigator.mediaDevices.getUserMedia(constraints);
  } catch (error) {
    const problem = describeMicrophoneProblem(error);
    if (problem) throw new MicrophoneError(problem);
    throw error;
  }
}
