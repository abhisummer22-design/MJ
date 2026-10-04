"""Deterministic chunking of a document into passages, on line boundaries.

**A line is never split.** Half a line of prose is not a readable citation, and half a line of source
code is not even valid source. That single rule drives the whole algorithm: chunk boundaries can only
ever fall between lines, so a passage is always a contiguous run of whole lines and
``line_start..line_end`` always describes it exactly.

**Greedy packing to a ceiling, with a preferred break point.** Lines are added while the passage stays
within ``max_chars`` (1800 by default - about 510 tokens, the edge of the embedding model's 512-token
window). When the next line would not fit, the break moves *back* to the last blank line at or after
``target_chars`` (1200, about 340 tokens), so prose breaks at a paragraph rather than mid-paragraph.
That gives both numbers a job: 1200 is where a break is preferred, 1800 is where one is forced.

1200 is not arbitrary. The vector has to describe the passage, and the embedding model truncates at
512 tokens: a 1200-character passage fits in one window with room to spare, so the similarity score
means "this passage" rather than "the first half of this passage". 1800 is the hard ceiling above
which that stops being true.

**A single line longer than the ceiling becomes a passage of its own.** It is never cut. The cost is
that a minified or machine-generated file yields passages the model only embeds the head of; the
alternative - cutting mid-line - produces passages that are neither readable nor quotable. Recorded
here because it is a real limitation, not an oversight.

**Overlap is carried in whole lines and counts toward the ceiling.** The next passage repeats the tail
of the one before it, which keeps a sentence that straddles a boundary fully present in at least one
passage. Two consequences worth knowing:

* The repeat is *at least* the immediately preceding line. ``overlap_chars`` (200) is a target, not a
  ceiling: cutting a line to hit a character budget would break the rule this whole module exists to
  keep. The repeat is counted against ``max_chars`` when the next passage is packed, so a generous
  repeat makes that passage shorter rather than oversized.
* On prose whose paragraphs are single long lines, one line is already over the 200-character target,
  so the repeat is exactly one paragraph and the passages stay under the ceiling. On code, where lines
  are short, it accumulates several lines.

**Every passage records its exact character span and line range**, so "the first and last chunks cover
the file" is a fact that can be checked rather than a claim. The packer stops as soon as a passage
reaches the end of the document, which is what makes that true by construction.
"""

from __future__ import annotations

import hashlib
import itertools
from dataclasses import dataclass

DEFAULT_TARGET_CHARS = 1200
DEFAULT_MAX_CHARS = 1800
DEFAULT_OVERLAP_CHARS = 200


@dataclass(frozen=True)
class TextChunk:
    """One passage: its text, where it came from, and in what order."""

    chunk_index: int
    content: str
    char_start: int
    char_end: int
    line_start: int
    line_end: int

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.content.encode("utf-8")).hexdigest()

    @property
    def is_blank(self) -> bool:
        return not self.content.strip()


def _line_spans(text: str) -> list[tuple[int, int]]:
    """Half-open character span of every line, with its terminator included.

    `splitlines(keepends=True)` is used rather than splitting on a single separator because it also
    recognises the other line boundaries Python knows (CRLF, CR, and the Unicode ones), so a file saved
    on Windows with CRLF is cut in the same places a file saved on Linux with LF is, and
    `text[char_start:char_end]` reassembles exactly.
    """
    spans: list[tuple[int, int]] = []
    offset = 0
    for line in text.splitlines(keepends=True):
        spans.append((offset, offset + len(line)))
        offset += len(line)
    return spans


def _repeat_start(lines: list[str], start: int, overlap_chars: int) -> int:
    """Which line the next passage's repeat should begin at, given that new content starts at `start`.

    Walks backwards from ``start - 1`` taking whole lines while they fit in ``overlap_chars``, and
    always takes at least the immediately preceding line. Returns ``start`` when overlap is switched
    off, which is what makes the passages contiguous and non-repeating.

    ``start`` is always at least 1 when this is called: the packer has taken at least one new line by
    then, so there is always a preceding line to consider.
    """
    if overlap_chars <= 0:
        return start
    k = start - 1
    total = len(lines[k])
    while k > 0 and total + len(lines[k - 1]) <= overlap_chars:
        k -= 1
        total += len(lines[k])
    return k


def chunk_text(
    text: str,
    *,
    target_chars: int = DEFAULT_TARGET_CHARS,
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> list[TextChunk]:
    """Split `text` into passages on line boundaries. Deterministic: same input, same output.

    A ceiling below ``target_chars`` would make the paragraph break unreachable, so the ceiling wins; a
    negative overlap is treated as none. Returns `[]` for text with nothing but whitespace, because a
    passage of blank lines has nothing to retrieve and would only cost tokens.
    """
    if not text or not text.strip():
        return []
    max_chars = max(1, max_chars)
    target_chars = max(1, min(target_chars, max_chars))
    overlap_chars = max(0, overlap_chars)

    spans = _line_spans(text)
    lines = [text[start:end] for start, end in spans]
    lengths = [len(line) for line in lines]

    chunks: list[TextChunk] = []
    start = 0  # first line of *new* content in this passage
    repeat_from = 0  # first line of this passage, repeat included

    while start < len(lines):
        # The repeat already occupies this much of the ceiling, so a generous repeat shortens the new
        # content rather than pushing the passage over `max_chars`.
        used = sum(lengths[repeat_from:start])
        last = start
        while last < len(lines) and (last == start or used + lengths[last] <= max_chars):
            used += lengths[last]
            last += 1

        if last < len(lines):
            # The next line does not fit. Prefer a blank line that leaves at least `target_chars` of
            # new prose in this passage, so a paragraph boundary beats a size cut.
            run = 0
            preferred = -1
            for candidate in range(start + 1, last + 1):
                run += lengths[candidate - 1]
                if candidate < last and not lines[candidate - 1].strip() and run >= target_chars:
                    preferred = candidate
            if preferred > 0:
                last = preferred

        chunks.append(
            TextChunk(
                chunk_index=len(chunks),
                content="".join(lines[repeat_from:last]),
                char_start=spans[repeat_from][0],
                char_end=spans[last - 1][1],
                line_start=repeat_from + 1,
                line_end=last,
            )
        )

        if last >= len(lines):
            # This passage reached the end of the document, so there is nothing left to cover. Without
            # this the loop walks on and emits a shrinking suffix per iteration - a 600-character note
            # came out as eight overlapping passages instead of one. It is also what makes
            # `chunks[-1].char_end == len(text)` true by construction.
            break

        start = last
        repeat_from = _repeat_start(lines, start, overlap_chars)

    return chunks


def covers_document(chunks: list[TextChunk], text: str) -> bool:
    """Whether the passages account for the whole document, from its first character to its last.

    Checked by span, not by concatenating: with overlap, concatenated text repeats. What has to hold is
    that the spans start at 0, end at the end of the text, and never leave a gap between them - so a
    claim of full coverage cannot be satisfied by a chunker that quietly dropped a middle section.
    """
    if not text.strip():
        return not chunks
    if not chunks:
        return False
    if chunks[0].char_start != 0 or chunks[-1].char_end != len(text):
        return False
    if any(chunk.char_end <= chunk.char_start for chunk in chunks):
        return False
    for earlier, later in itertools.pairwise(chunks):
        if later.char_start > earlier.char_end:
            return False
    return True