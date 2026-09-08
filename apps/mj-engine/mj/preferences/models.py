"""User-controlled preference schema.

Every preference here changes real behaviour somewhere. A settings screen full of
switches that quietly do nothing is worse than no settings screen, so nothing is added
to this model until the code that honours it exists.
"""

from enum import Enum

from pydantic import BaseModel, Field


class ReplyLanguage(str, Enum):
    """Language MJ answers in, regardless of what the user typed."""

    AUTO = "auto"
    HINGLISH = "hinglish"
    HINDI = "hindi"
    ENGLISH = "english"


class ReplyStyle(str, Enum):
    """How much MJ says in a normal answer."""

    SHORT = "short"
    DETAILED = "detailed"


class VoiceName(str, Enum):
    """Gemini Live prebuilt voices MJ can speak with."""

    KORE = "Kore"
    LEDA = "Leda"
    AOEDE = "Aoede"
    PUCK = "Puck"
    CHARON = "Charon"


class WakeWord(str, Enum):
    """Wake phrases MJ can listen for: openWakeWord's pretrained models, plus "hey_mj",
    a custom model trained specifically for this project (see mj.voice.wake_word for how
    it was trained and its measured accuracy). "hey jarvis" stays the default, as the
    option that ships with MJ rather than one this project trained itself.
    """

    HEY_JARVIS = "hey_jarvis"
    HEY_MYCROFT = "hey_mycroft"
    ALEXA = "alexa"
    HEY_MJ = "hey_mj"
    HEY_RHASSPY = "hey_rhasspy"


class UserPreferences(BaseModel):
    """The complete set of preferences, with the defaults MJ ships with."""

    reply_language: ReplyLanguage = Field(
        default=ReplyLanguage.AUTO,
        description="Language for replies; 'auto' mirrors whatever the user wrote in",
    )
    reply_style: ReplyStyle = Field(
        default=ReplyStyle.SHORT,
        description="Whether normal answers stay brief or expand into detail",
    )
    voice_name: VoiceName = Field(
        default=VoiceName.KORE,
        description="Prebuilt voice used for spoken replies",
    )
    memory_capture_enabled: bool = Field(
        default=True,
        description="Whether MJ stores facts the user explicitly asks it to remember",
    )
    proactive_enabled: bool = Field(
        default=False,
        description=(
            "Whether MJ surfaces things it noticed (unfinished tasks, waiting approvals, "
            "system strain) without being asked. Off until the user turns it on."
        ),
    )
    wake_word_enabled: bool = Field(
        default=False,
        description=(
            "Whether MJ listens continuously for its wake word. Off until the user turns "
            "it on: always-on listening is the user's call, not a default."
        ),
    )
    wake_word: WakeWord = Field(
        default=WakeWord.HEY_JARVIS,
        description="Phrase that starts a voice conversation when always-on listening is enabled",
    )


LANGUAGE_PROMPT_RULES: dict[ReplyLanguage, str] = {
    ReplyLanguage.AUTO: (
        "Reply in the language the user wrote in. Hindi gets Hindi, Hinglish gets Hinglish, "
        "English gets English. Match their script as well as their language."
    ),
    ReplyLanguage.HINGLISH: (
        "Always reply in Hinglish - Hindi written in the Latin script, mixed naturally with "
        "English words - no matter which language the user wrote in."
    ),
    ReplyLanguage.HINDI: "Always reply in Hindi, in Devanagari script, no matter which language the user wrote in.",
    ReplyLanguage.ENGLISH: "Always reply in English, no matter which language the user wrote in.",
}

STYLE_PROMPT_RULES: dict[ReplyStyle, str] = {
    ReplyStyle.SHORT: (
        "Keep it short. A simple question or an unconnected-capability reply is one or two "
        "sentences. No headings, no numbered lists, and no emoji for those. Expand into "
        "structure only when the user asks something that genuinely needs explanation."
    ),
    ReplyStyle.DETAILED: (
        "Give a complete answer with the reasoning behind it, and use structure - short "
        "paragraphs or lists - when it makes the answer easier to follow. Still no filler "
        "and no repeating the question back."
    ),
}
