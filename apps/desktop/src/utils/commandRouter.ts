/**
 * Local and System Command Detection and Routing for Desktop UI.
 */

// Matches clear chat / conversation intent variants across English, Hinglish, and slash-commands
const CLEAR_CHAT_RE =
  /^(?:(?:please|can\s+you|could\s+you)\s+)?(?:\/)?(?:clear|delete|erase|reset|clean|empty|remove)(?:[-_\s]+(?:the\s+)?)?(?:chat|conversation|messages?|chat[-_\s]*history|history)(?:\s+(?:history|all))?(?:\s+(?:please|karo|kar\s+do|now))?[.!?]*$|^(?:chat|conversation|messages?|chat[-_\s]*history)\s+(?:ko\s+)?(?:clear|delete|erase|reset|saaf|hatao|mitao)(?:\s+(?:karo|kar\s+do|please))?[.!?]*$|^\/clear(?:[-_\s]*chat)?$/i;


export type LocalCommandType = "CLEAR_CHAT" | null;

/**
 * Detect whether user input is a local system/client management command.
 *
 * @param input Raw text entered by the user
 * @returns LocalCommandType indicating the recognized command, or null if normal chat
 */
export function detectLocalCommand(input: string): LocalCommandType {
  if (!input) {
    return null;
  }
  const trimmed = input.trim();
  if (CLEAR_CHAT_RE.test(trimmed)) {
    return "CLEAR_CHAT";
  }
  return null;
}
