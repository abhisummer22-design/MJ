"""Response integrity guards for user-facing AI output.

These guards are deliberately narrow. They remove provider protocol fragments that
were never meant to reach a user (reasoning-model ``<think>`` blocks, empty or
whitespace-only completions) and they report when a completion was cut short by the
provider's token budget. They never rewrite MJ's wording and never invent replacement
text: a truncated answer stays truncated and is reported as such rather than being
patched up with generated filler.
"""

import re

from mj.core.logging import get_logger

logger = get_logger("mj.ai.response_guard")

REASONING_BLOCK_PATTERN = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
"""Complete reasoning block emitted by models such as Qwen3."""

UNCLOSED_REASONING_PATTERN = re.compile(r"<think>.*\Z", re.DOTALL | re.IGNORECASE)
"""Reasoning block whose closing tag never arrived because generation was cut off."""

TRUNCATED_FINISH_REASONS = frozenset({"length", "max_tokens"})
"""Provider finish reasons meaning the completion hit the token budget mid-answer."""


def strip_reasoning_blocks(text: str) -> str:
    """Remove reasoning-model internal monologue from user-facing text.

    Args:
        text: Raw completion text from the provider.

    Returns:
        Text with complete and unterminated ``<think>`` blocks removed.
    """
    cleaned = REASONING_BLOCK_PATTERN.sub("", text)
    cleaned = UNCLOSED_REASONING_PATTERN.sub("", cleaned)
    return cleaned


def sanitize_ai_text(text: str | None) -> str:
    """Return text safe to show to the user, or an empty string if nothing is left.

    Args:
        text: Raw completion text, possibly ``None`` from a malformed provider payload.

    Returns:
        Sanitized text, stripped of internal protocol fragments and outer whitespace.
    """
    if not text:
        return ""
    return strip_reasoning_blocks(text).strip()


def is_renderable(text: str | None) -> bool:
    """Report whether sanitized text carries content worth showing to the user."""
    return bool(sanitize_ai_text(text))


def is_truncated(finish_reason: str | None) -> bool:
    """Report whether the provider stopped generation because of the token budget."""
    return bool(finish_reason) and finish_reason.lower() in TRUNCATED_FINISH_REASONS


class StreamTextFilter:
    """Stateful filter that keeps reasoning blocks out of a token stream.

    A ``<think>`` tag can be split across streamed chunks, so the filter holds back any
    trailing text that could still turn out to be the start of a tag and releases it
    once the next chunk proves it is ordinary content.
    """

    _OPEN_TAG = "<think>"
    _CLOSE_TAG = "</think>"
    _MAX_HELD = max(len(_OPEN_TAG), len(_CLOSE_TAG))

    def __init__(self) -> None:
        self._buffer = ""
        self._in_reasoning_block = False

    def feed(self, chunk: str) -> str:
        """Consume one streamed chunk and return the portion safe to emit now."""
        if not chunk:
            return ""

        self._buffer += chunk
        emitted: list[str] = []

        while True:
            if self._in_reasoning_block:
                close_at = self._buffer.find(self._CLOSE_TAG)
                if close_at == -1:
                    self._buffer = self._buffer[-(self._MAX_HELD - 1) :] if self._buffer else ""
                    break
                self._buffer = self._buffer[close_at + len(self._CLOSE_TAG) :]
                self._in_reasoning_block = False
                continue

            open_at = self._buffer.find(self._OPEN_TAG)
            if open_at != -1:
                emitted.append(self._buffer[:open_at])
                self._buffer = self._buffer[open_at + len(self._OPEN_TAG) :]
                self._in_reasoning_block = True
                continue

            hold = self._partial_tag_length(self._buffer)
            if hold:
                emitted.append(self._buffer[: len(self._buffer) - hold])
                self._buffer = self._buffer[len(self._buffer) - hold :]
            else:
                emitted.append(self._buffer)
                self._buffer = ""
            break

        return "".join(emitted)

    def flush(self) -> str:
        """Release any held-back text once the stream has ended."""
        if self._in_reasoning_block:
            self._buffer = ""
            return ""
        remaining, self._buffer = self._buffer, ""
        return remaining

    @classmethod
    def _partial_tag_length(cls, text: str) -> int:
        """Return how many trailing characters could still become a reasoning tag."""
        for size in range(min(cls._MAX_HELD - 1, len(text)), 0, -1):
            tail = text[-size:]
            if cls._OPEN_TAG.startswith(tail) or cls._CLOSE_TAG.startswith(tail):
                return size
        return 0
