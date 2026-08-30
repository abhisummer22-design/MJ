"""Policy rules, trust weights, and security filters for long-term memory."""

import re
from typing import Final

from mj.memory.models import MemoryCandidate, MemorySource

# Trust weights mapped to source origins
SOURCE_TRUST_MAP: Final[dict[MemorySource, float]] = {
    MemorySource.USER_EXPLICIT: 1.00,
    MemorySource.USER_CONFIRMED: 0.90,
    MemorySource.SYSTEM_DERIVED: 0.70,
    MemorySource.IMPORTED: 0.60,
    MemorySource.ASSISTANT_INFERRED: 0.40,
}

# Regex patterns identifying confidential tokens, API keys, credentials, and passwords
SENSITIVE_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(r"\bmj_live_[a-zA-Z0-9_\-]{20,}\b", re.IGNORECASE),
    re.compile(r"\bsk-[a-zA-Z0-9_\-]{20,}\b", re.IGNORECASE),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"),
    re.compile(r"\b(?:bearer|token)\s+[a-zA-Z0-9_\-\.]{20,}\b", re.IGNORECASE),
    re.compile(r"\b(?:password|passwd|pwd)\s*[:=]\s*\S+\b", re.IGNORECASE),
    re.compile(r"\b(?:api_key|apikey|secret_key|private_key)\s*[:=]\s*\S+\b", re.IGNORECASE),
    re.compile(r"\b(?:oauth_token|refresh_token|access_token)\s*[:=]\s*\S+\b", re.IGNORECASE),
    re.compile(r"-----BEGIN\s+(?:RSA\s+)?PRIVATE\s+KEY-----", re.IGNORECASE),
]

# Patterns for one-off transient chat statements
CASUAL_CHAT_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(r"\b(?:today\s+i\s+am\s+(?:tired|bored|happy|hungry|sleepy))\b", re.IGNORECASE),
    re.compile(r"\b(?:aaj\s+main\s+(?:thak|bored|khush)\s+gaya)\b", re.IGNORECASE),
    re.compile(r"\b(?:hello|hi|hey|hlw|namaste|kya\s+haal\s+hai)\b", re.IGNORECASE),
    re.compile(r"\b(?:theek\s+hai|achha|ok|okay|hmmm|hmm|sure|cool)\b", re.IGNORECASE),
    re.compile(r"^\d+\s*[\+\-\*\/]\s*\d+(?:\s*kitna\s*hota\s*hai|\s*\=)?$", re.IGNORECASE),
]


def contains_sensitive_data(text: str) -> bool:
    """Return True if text contains credentials, private keys, or API tokens."""
    for pattern in SENSITIVE_PATTERNS:
        if pattern.search(text):
            return True
    return False


def is_casual_chat(text: str) -> bool:
    """Return True if text matches temporary transient expressions not worthy of long-term persistence."""
    lower = text.lower().strip()
    for pattern in CASUAL_CHAT_PATTERNS:
        if pattern.search(lower):
            return True
    return False


def evaluate_memory_policy(candidate: MemoryCandidate) -> tuple[bool, str]:
    """Evaluate candidate against safety, trust, and persistence policies."""
    # 1. Security Check: Block credentials and secret tokens unconditionally
    if contains_sensitive_data(candidate.content) or contains_sensitive_data(candidate.normalized_content):
        return False, "REJECTED_SENSITIVE_CREDENTIALS"

    # Also check candidate metadata for sensitive values
    for val in candidate.metadata.values():
        if isinstance(val, str) and contains_sensitive_data(val):
            return False, "REJECTED_SENSITIVE_CREDENTIALS"

    # 2. Transient Noise Check: Block casual chit-chat
    if candidate.source == MemorySource.ASSISTANT_INFERRED and is_casual_chat(candidate.content):
        return False, "REJECTED_CASUAL_CHAT"

    # 3. Low Importance / Confidence Filter
    if candidate.importance < 0.20 and candidate.source == MemorySource.ASSISTANT_INFERRED:
        return False, "REJECTED_LOW_IMPORTANCE"

    if candidate.confidence < 0.30:
        return False, "REJECTED_LOW_CONFIDENCE"

    return True, "APPROVED"
