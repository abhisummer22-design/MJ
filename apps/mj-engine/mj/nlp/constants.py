"""Enumerations and lexical constants for NLP input processing."""

import re
from enum import Enum


class LanguageCode(str, Enum):
    """Supported language classification codes."""

    EN = "EN"
    HI = "HI"
    HINGLISH = "HINGLISH"
    MIXED = "MIXED"
    UNKNOWN = "UNKNOWN"


class InputType(str, Enum):
    """User input modality."""

    TEXT = "TEXT"
    VOICE = "VOICE"
    SYSTEM = "SYSTEM"


class UtteranceCategory(str, Enum):
    """High-level classification of utterance intent style."""

    QUESTION = "QUESTION"
    COMMAND = "COMMAND"
    CONVERSATIONAL = "CONVERSATIONAL"
    AMBIGUOUS = "AMBIGUOUS"


# ==========================================
# Lexical Dictionaries & Patterns
# ==========================================

# Devanagari Unicode Regex Pattern
DEVANAGARI_REGEX = re.compile(r"[\u0900-\u097F]")

# English Question Markers
EN_QUESTION_STARTERS = {
    "what",
    "why",
    "when",
    "where",
    "who",
    "whom",
    "whose",
    "which",
    "how",
    "is",
    "are",
    "am",
    "was",
    "were",
    "can",
    "could",
    "will",
    "would",
    "should",
    "do",
    "does",
    "did",
    "have",
    "has",
    "had",
}

# Hindi / Hinglish Question Markers
HI_QUESTION_MARKERS = {
    "kya",
    "kaise",
    "kyu",
    "kyun",
    "kab",
    "kaha",
    "kahan",
    "kaun",
    "kitna",
    "kitne",
    "kitni",
    "kiske",
    "kiski",
    "kisko",
    "batao",
    "bataiye",
    "kya?",
    "क्या",
    "कैसे",
    "क्यों",
    "कब",
    "कहाँ",
    "कौन",
    "कितना",
    "कितने",
    "कितनी",
    "बताओ",
    "बताइए",
}

# Common Hinglish Vocabulary Words
HINGLISH_VOCABULARY = {
    "kholo",
    "khol",
    "kholna",
    "kholde",
    "kholdo",
    "band",
    "karo",
    "kar",
    "karna",
    "kardo",
    "karde",
    "chalao",
    "rok",
    "rokdo",
    "batao",
    "bhejo",
    "hatao",
    "thoda",
    "thodi",
    "kam",
    "zyada",
    "jyada",
    "bhai",
    "yaar",
    "mera",
    "meri",
    "mere",
    "tera",
    "teri",
    "tere",
    "aaj",
    "kal",
    "hoon",
    "hai",
    "hain",
    "tha",
    "thi",
    "the",
    "kaise",
    "kya",
    "kyun",
    "kyu",
    "acha",
    "theek",
    "namaste",
    "shukriya",
    "dhanyawad",
    "mujhe",
    "tumhe",
    "apna",
    "apni",
    "nahi",
    "mat",
    "dekh",
    "dekho",
    "sunte",
    "suno",
    "ho",
    "raha",
    "rahi",
    "rahe",
}

# English Command Action Verbs
EN_COMMAND_VERBS = {
    "open",
    "launch",
    "start",
    "run",
    "close",
    "stop",
    "kill",
    "terminate",
    "create",
    "delete",
    "remove",
    "find",
    "search",
    "set",
    "turn",
    "switch",
    "increase",
    "decrease",
    "mute",
    "unmute",
    "play",
    "pause",
    "show",
    "display",
    "send",
    "write",
    "read",
    "copy",
    "move",
    "download",
}

# Hindi / Hinglish Command Action Indicators
HI_COMMAND_MARKERS = {
    "kholo",
    "khol",
    "kholna",
    "kholde",
    "kholdo",
    "band",
    "karo",
    "kar",
    "kardo",
    "karde",
    "chalao",
    "chalado",
    "rok",
    "rokdo",
    "hatao",
    "hatado",
    "bhejo",
    "bhejdo",
    "badhao",
    "ghatao",
    "likho",
    "dikhao",
    "khologe",
    "खोलो",
    "खोल",
    "खोलिए",
    "बंद",
    "करो",
    "कर",
    "करिए",
    "चलाओ",
    "रोक",
    "हटाओ",
    "भेजो",
    "दिखाओ",
    "लिखो",
}

# Conversational Greetings and Social Phrases
CONVERSATIONAL_PHRASES = {
    "hello",
    "hi",
    "hey",
    "hlw",
    "namaste",
    "namaskar",
    "good morning",
    "good evening",
    "good afternoon",
    "good night",
    "bye",
    "goodbye",
    "alvida",
    "kaise ho",
    "kya haal hai",
    "how are you",
    "how do you do",
    "thank you",
    "thanks",
    "shukriya",
    "dhanyawad",
    "thak gaya",
    "thak gayi",
    "tired",
    "bhai kya kar raha",
    "नमस्ते",
    "नमस्कार",
    "धन्यवाद",
    "अलविदा",
    "शुक्रिया",
}
