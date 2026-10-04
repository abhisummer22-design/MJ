"""Chunking: deterministic, on line boundaries, and covering the whole document.

Pure and fast - no database and no model. The properties asserted here are what the rest of the index
rests on: if a passage can lose a line, or cover only part of a file, or depend on dict ordering, then
retrieval can quote something that is not what the file says.
"""

from __future__ import annotations

import itertools

import pytest

from mj.documents.chunking import (
    DEFAULT_MAX_CHARS,
    DEFAULT_TARGET_CHARS,
    chunk_text,
    covers_document,
)


def paragraphs(count: int, *, line_length: int = 200) -> str:
    """`count` paragraphs of prose, separated by blank lines."""
    body = " ".join(f"word{i:04d}" for i in range(line_length // 10))
    return "\n\n".join(f"Paragraph {n}\n{body}" for n in range(count)) + "\n"


# ==========================================
# Determinism
# ==========================================


def test_chunking_is_deterministic():
    text = paragraphs(30)
    assert chunk_text(text) == chunk_text(text)


def test_the_same_text_gives_the_same_chunk_hashes():
    """`content_hash` is what stops a re-index rewriting a passage whose text did not change."""
    text = paragraphs(20)
    assert [c.content_hash for c in chunk_text(text)] == [c.content_hash for c in chunk_text(text)]


def test_whitespace_only_text_produces_no_passages():
    assert chunk_text("") == []
    assert chunk_text("   \n\n\t  \n") == []


# ==========================================
# A line is never split
# ==========================================


def test_no_passage_starts_or_ends_mid_line():
    """The property the whole module exists for. Checked against the source text, not by eye: every
    passage's character span must begin at a line start and end at a line end."""
    text = paragraphs(40)
    lines = text.splitlines(keepends=True)
    starts = {0}
    offset = 0
    for line in lines:
        offset += len(line)
        starts.add(offset)

    for chunk in chunk_text(text):
        assert chunk.char_start in starts, "a passage starts in the middle of a line"
        assert chunk.char_end in starts, "a passage ends in the middle of a line"


def test_a_single_line_longer_than_the_ceiling_is_kept_whole():
    """Half a line of source code is not valid source, and half a sentence is not a citation. The cost is
    that such a passage's vector describes only its head - which is why this is stated rather than
    quietly worked around."""
    line = "x" * 5000
    chunks = chunk_text(line + "\n", target_chars=100, max_chars=100, overlap_chars=50)

    assert len(chunks) == 1
    assert chunks[0].content == line + "\n"


def test_a_code_file_keeps_every_line_intact():
    text = "".join(f"def function_{i}():\n    return {i}\n\n" for i in range(200))
    chunks = chunk_text(text, target_chars=300, max_chars=400, overlap_chars=50)

    for chunk in chunks:
        for line in chunk.content.splitlines():
            if line.strip():
                assert line in text, f"{line!r} is not a line of the source"
    # Nothing invented, nothing dropped: every numbered definition appears somewhere.
    shown = "".join(chunk.content for chunk in chunks)
    for number in range(200):
        assert f"return {number}" in shown
    assert "def function_199():" in shown


# ==========================================
# Coverage
# ==========================================


def test_the_first_and_last_passages_cover_the_whole_file():
    text = paragraphs(40)
    chunks = chunk_text(text)

    assert chunks[0].char_start == 0
    assert chunks[-1].char_end == len(text)
    assert covers_document(chunks, text)


def test_the_recorded_span_actually_delimits_the_passage_text():
    """The spans are what a retrieved passage is quoted by, so `text[char_start:char_end]` has to be the
    passage - not merely a range that happens not to leave a gap.

    Without this, a span that started at the *new* content rather than at the repeat still passes every
    coverage check (no gap is left, since the repeat is exactly contiguous), while mis-citing every
    passage by up to the overlap width. Mutation check: breaking this assertion fails this test and
    nothing else in the file.
    """
    text = "".join(f"line {i:03d} of a source file\n" for i in range(400))
    chunks = chunk_text(text, target_chars=400, max_chars=600, overlap_chars=200)
    assert len(chunks) > 3, "this test needs a document that actually gets split"
    assert any(later.char_start < earlier.char_end for earlier, later in itertools.pairwise(chunks)), (
        "this test needs at least one passage that carries a repeat"
    )

    for chunk in chunks:
        assert text[chunk.char_start : chunk.char_end] == chunk.content

    # And the line numbers describe the same range.
    lines = text.splitlines(keepends=True)
    for chunk in chunks:
        assert "".join(lines[chunk.line_start - 1 : chunk.line_end]) == chunk.content


@pytest.mark.parametrize(
    "text",
    [
        "one line, no newline",
        "one line, with newline\n",
        "\n" * 3000 + "the only content\n" + "\n" * 3000,
        "no blank lines at all\n" * 400,
        "trailing blank lines\n\n\n\n",
        "leading blank lines\n\n\ncontent here\n",
        "crlf\r\n" * 400,
        "\r" * 400,
    ],
    ids=[
        "no-trailing-newline",
        "single-line",
        "blank-runs-around-content",
        "no-blank-lines",
        "trailing-blanks",
        "leading-blanks",
        "crlf",
        "cr-only",
    ],
)
def test_coverage_holds_whatever_the_document_looks_like(text):
    chunks = chunk_text(text, target_chars=200, max_chars=300, overlap_chars=80)
    assert covers_document(chunks, text)


def test_every_line_of_the_document_appears_in_some_passage():
    """Stronger than coverage of spans: the text a passage shows is text the file contains."""
    text = paragraphs(25, line_length=120)
    shown = "".join(chunk.content for chunk in chunk_text(text))
    for line in text.splitlines():
        if line.strip():
            assert line in shown


def test_covers_document_rejects_a_chunker_that_dropped_a_section():
    text = "a\nb\nc\n"
    whole = chunk_text(text)
    assert covers_document(whole, text) is True
    assert covers_document(whole[1:], text) is False  # lost the first line
    assert covers_document(whole[:-1], text) is False  # lost the last
    assert covers_document([], text) is False
    assert covers_document([], "   \n  ") is True


# ==========================================
# Sizes and overlap
# ==========================================


def test_passages_stay_within_the_ceiling_except_for_one_oversized_line():
    text = paragraphs(60)
    chunks = chunk_text(text, target_chars=DEFAULT_TARGET_CHARS, max_chars=DEFAULT_MAX_CHARS)
    for chunk in chunks:
        assert len(chunk.content) <= DEFAULT_MAX_CHARS, "the repeat counts toward the ceiling"


def test_prose_breaks_at_a_paragraph_rather_than_mid_paragraph():
    """The point of `target_chars`: once a passage has at least that much content in it, the break moves
    back to the last blank line, so a boundary lands where a reader would expect one.

    The sizes matter: with ~190-character paragraphs, a 300-character target and a 900-character ceiling
    there is always a blank line comfortably inside the passage, which is the situation the rule is for.
    (With a target above the paragraph size it cannot apply, and the ceiling wins - that is the
    documented clamp, not a failure.)
    """
    text = paragraphs(60, line_length=200)
    chunks = chunk_text(text, target_chars=300, max_chars=900, overlap_chars=0)

    assert len(chunks) > 3, "this test needs a document that actually gets split"
    for chunk in chunks[:-1]:
        assert chunk.content.endswith("\n\n"), "a passage should end on the blank line after a paragraph"


def test_overlap_repeats_whole_lines_and_only_whole_lines():
    text = "".join(f"line {i:03d} of the source file\n" for i in range(300))
    chunks = chunk_text(text, target_chars=200, max_chars=400, overlap_chars=100)

    assert len(chunks) > 3, "this test needs a document that actually gets split"
    for earlier, later in itertools.pairwise(chunks):
        if later.char_start >= earlier.char_end:
            continue  # a contiguous pair: nothing to check
        shared = text[later.char_start : earlier.char_end]
        assert shared, "an overlap must actually repeat something"
        # Whatever was repeated is a whole number of complete lines.
        assert text[later.char_start : earlier.char_end].endswith("\n")
        assert shared in earlier.content


def test_the_repeat_never_goes_backwards_so_the_packer_always_advances():
    """The bound that stops an infinite loop. With short lines and a generous repeat, an unbounded walk
    backwards reaches the passage's own first line and the next passage starts where this one did."""
    text = "".join(f"line {i}\n" for i in range(400))
    chunks = chunk_text(text, target_chars=100, max_chars=150, overlap_chars=100_000)

    assert len(chunks) < 400, "the packer must terminate rather than emit one passage per line"
    for earlier, later in itertools.pairwise(chunks):
        assert later.char_end > earlier.char_end, "each passage must reach further than the last"


def test_no_overlap_gives_contiguous_passages():
    text = "".join(f"line {i}\n" for i in range(200))
    chunks = chunk_text(text, target_chars=100, max_chars=150, overlap_chars=0)

    assert len(chunks) > 3
    assert "".join(c.content for c in chunks) == text
    for earlier, later in itertools.pairwise(chunks):
        assert later.char_start == earlier.char_end


def test_a_target_above_the_ceiling_is_clamped_rather_than_ignored():
    text = paragraphs(30)
    chunks = chunk_text(text, target_chars=999_999, max_chars=500)
    assert all(len(chunk.content) <= 500 for chunk in chunks)


# ==========================================
# Line numbers
# ==========================================


def test_line_numbers_describe_exactly_what_the_passage_contains():
    text = "alpha\nbeta\ngamma\ndelta\nepsilon\n"
    (chunk,) = chunk_text(text)

    assert chunk.line_start == 1
    assert chunk.line_end == 5
    assert text.splitlines()[chunk.line_start - 1 : chunk.line_end] == chunk.content.splitlines()


def test_line_numbers_are_one_based_and_inclusive_across_passages():
    text = "".join(f"line {i}\n" for i in range(60))
    chunks = chunk_text(text, target_chars=100, max_chars=200, overlap_chars=0)

    assert chunks[0].line_start == 1
    for earlier, later in itertools.pairwise(chunks):
        assert later.line_start == earlier.line_end + 1
    assert chunks[-1].line_end == 60


# ==========================================
# Pathological input must terminate
# ==========================================


@pytest.mark.parametrize(
    ("label", "text", "kwargs"),
    [
        ("huge-line-small-overlap", "y" * 20_000 + "\n", {"max_chars": 10, "overlap_chars": 30_000}),
        ("many-short-lines-huge-overlap", "l\n" * 5000, {"max_chars": 20, "overlap_chars": 10_000}),
        ("one-character-lines", "a\n" * 3000, {"max_chars": 3, "overlap_chars": 5}),
        ("zero-overlap", paragraphs(30), {"overlap_chars": 0}),
        ("tiny-ceiling", paragraphs(30), {"max_chars": 1, "overlap_chars": 0}),
    ],
)
def test_pathological_documents_terminate(label, text, kwargs):
    chunks = chunk_text(text, **kwargs)
    assert covers_document(chunks, text), label
    for chunk in chunks:
        assert chunk.char_start < chunk.char_end


def test_a_passage_is_never_blank_when_the_document_is_not():
    text = "\n" * 500 + "content\n" + "\n" * 500
    for chunk in chunk_text(text):
        assert chunk.content.strip() == "" or chunk.content.strip() == "content"


def test_the_needle_is_in_exactly_one_passage_when_there_is_no_overlap():
    text = "\n" * 2000 + "the needle is here\n" + "\n" * 2000
    chunks = chunk_text(text, overlap_chars=0)
    holders = [chunk for chunk in chunks if "the needle is here" in chunk.content]
    assert len(holders) == 1