/**
 * Pulls a human-readable message out of whatever a catch block received.
 *
 * `instanceof Error` alone misses real failures: getUserMedia rejects with a
 * DOMException (NotFoundError, NotAllowedError, ...), which does not reliably satisfy it
 * across engines. Checking for a `.message` property covers that case too, rather than
 * every such failure falling through to the generic fallback.
 */
export function getErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error) return err.message;
  if (err && typeof err === "object" && "message" in err && typeof (err as { message: unknown }).message === "string") {
    return (err as { message: string }).message;
  }
  return fallback;
}
