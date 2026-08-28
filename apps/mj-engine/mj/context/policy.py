"""Configuration policies and reference recognition patterns for conversational context."""

# Bounded context window limits
CONTEXT_MAX_TURNS: int = 10
CONTEXT_MAX_ACTIONS: int = 10
CONTEXT_MAX_REFERENCES: int = 10

# Pronoun & Demonstrative References
CONTAINER_REFERENCES = {
    "usme",
    "isme",
    "in it",
    "inside",
    "there",
    "therein",
    "us main",
    "is main",
}

OBJECT_REFERENCES = {
    "usko",
    "isko",
    "use",
    "ise",
    "yeh",
    "ye",
    "woh",
    "it",
    "this",
    "that",
    "same",
    "same one",
    "wahi",
}

ORDINAL_REFERENCES = {
    "pehla wala",
    "pehla",
    "doosra wala",
    "doosra",
    "teesra wala",
    "teesra",
    "first one",
    "second one",
    "third one",
    "last one",
    "previous one",
    "agle wala",
}

ALL_REFERENCE_TRIGGERS = CONTAINER_REFERENCES | OBJECT_REFERENCES | ORDINAL_REFERENCES

# User correction indicator markers
CORRECTION_MARKERS = {
    "nahi",
    "nahin",
    "no",
    "not this",
    "instead",
    "rather",
    "mat karo",
    "galat",
}
