"""Policy definitions, thresholds, and boundary constants for working context management."""

from typing import Final

# Bounded capacity thresholds
CONTEXT_MAX_TURNS: Final[int] = 10
CONTEXT_MAX_ENTITIES: Final[int] = 20
CONTEXT_MAX_REFERENCES: Final[int] = 10
CONTEXT_MAX_ACTIONS: Final[int] = 10
CONTEXT_MAX_TOPICS: Final[int] = 5

# Correction cue words (Hinglish + English)
CORRECTION_MARKERS: Final[list[str]] = [
    "nahi",
    "no",
    "not that",
    "instead",
    "badlo",
    "change to",
    "actually",
    "galat",
    "wrong",
    "mat karo",
    "don't",
]

# Explicit topic switching markers (Hinglish + English)
TOPIC_SHIFT_MARKERS: Final[list[str]] = [
    "waise",
    "by the way",
    "btw",
    "chalo ab",
    "aur haan",
    "leaving that",
    "dusra",
    "next",
    "weather",
    "chhod do",
    "forget that",
]

# Follow-up continuation cues that maintain existing topic
TOPIC_CONTINUATION_MARKERS: Final[list[str]] = [
    "usme",
    "uske",
    "usko",
    "isme",
    "iske",
    "isko",
    "wahi",
    "same",
    "aur",
    "kya",
    "batao",
    "tell me",
    "how about",
    "what about",
    "karo",
    "bana do",
    "kholo",
]
