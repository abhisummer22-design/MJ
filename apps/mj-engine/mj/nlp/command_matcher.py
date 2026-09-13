"""Command and local intent pattern matching for system management actions."""

import re

# Comprehensive patterns matching clear-chat / delete-conversation commands.
# Supports:
# - "clear chat", "clear chat history", "clear conversation", "clear messages"
# - "delete chat", "delete chat history", "delete conversation"
# - "clean chat", "reset chat", "empty chat"
# - Case variations: "Clear Chat", "CLEAR CHAT", etc.
# - Slash commands: "/clear", "/clear-chat", "/clearchat"
# - Politeness & prefixes/suffixes: "please clear chat", "clear chat please", "clear chat now"
# - Hindi/Hinglish: "chat clear karo", "chat delete karo", "chat ko clear kar do"
_CLEAR_CHAT_PATTERN = re.compile(
    r"^(?:(?:please|can\s+you|could\s+you)\s+)?"
    r"(?:/)?(?:clear|delete|erase|reset|clean|empty|remove)"
    r"(?:[-_\s]+(?:the\s+)?)?"
    r"(?:chat|conversation|messages?|chat[-_\s]*history|history)"
    r"(?:\s+(?:history|all))?"
    r"(?:\s+(?:please|karo|kar\s+do|now))?[.!?]*$"
    r"|"
    r"^(?:chat|conversation|messages?|chat[-_\s]*history)"
    r"\s+(?:ko\s+)?"
    r"(?:clear|delete|erase|reset|saaf|hatao|mitao)"
    r"(?:\s+(?:karo|kar\s+do|please))?[.!?]*$"
    r"|"
    r"^/clear(?:[-_\s]*chat)?$",
    re.IGNORECASE,
)



def is_clear_chat_command(text: str | None) -> bool:
    """Detect whether a user input expresses a local clear-chat management command.

    Args:
        text: Raw or normalized user input string.

    Returns:
        True if the text matches clear-chat command intent, False otherwise.
    """
    if not text:
        return False
    clean = text.strip()
    return bool(_CLEAR_CHAT_PATTERN.match(clean))
