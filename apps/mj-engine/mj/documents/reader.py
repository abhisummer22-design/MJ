"""Reading plain-text files off disk: encoding that survives Windows, and a hard root boundary.

Two jobs, both of which exist because the alternative is worse.

**Encoding.** The files a Windows user points MJ at are frequently not UTF-8. Notepad still writes
UTF-16 with a BOM by default, older Windows tooling writes cp1252, and a file saved from a Latin-1
editor has bytes that are not valid UTF-8 at all. A chunker that raises on one bad byte is a chunker
the user cannot use, so decoding here is a ladder rather than a single `decode("utf-8")`: BOM, then
strict UTF-8, then a NUL-parity guess for BOM-less UTF-16, then cp1252, and only then UTF-8 with
replacement characters - which always succeeds. The encoding actually used is recorded, so a passage
that came out as mojibake can be traced back to the file that caused it.

**The root boundary.** `DOCUMENT_ROOTS` is the only thing MJ is allowed to read, and it is enforced
in three places rather than one, because each catches something the others miss:

1. The walk never descends into a symlinked directory and never yields a symlinked file
   (`followlinks=False`, plus the prune below). A link is not a file inside the root.
2. Every candidate path is `resolve()`d - which follows symlinks *and* Windows junctions, the latter
   invisibly to `islink()` - and then checked for containment against a resolved root.
3. The same containment check runs again inside the ingest service, immediately before the read, so
   a path that reached the reader by some other route still cannot get out.

Layer 2 is the one that decides. Layers 1 and 3 exist so that the check is not the only thing
standing between a root and the rest of the disk, and so that the offending path is dropped at the
earliest point with a reason attached.
"""

from __future__ import annotations

import codecs
import os
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

BOM_ENCODINGS: tuple[tuple[bytes, str], ...] = (
    # UTF-32 first: its little-endian BOM starts with the UTF-16-LE BOM, so testing UTF-16 first would
    # decode a UTF-32 file as UTF-16 and produce two NUL characters between every real one.
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)
"""Ordered longest-BOM-first, so the two-byte UTF-16 BOMs cannot shadow the four-byte UTF-32 ones."""

_SNIFF_BYTES = 1024
_NUL_RATIO_FOR_UTF16 = 0.2
"""Fraction of NUL bytes in the first kilobyte above which a BOM-less file is assumed to be UTF-16.

Deliberately well above zero. UTF-16 ASCII text has a NUL in every other byte, and a UTF-16 file
with non-Latin text has fewer; UTF-8 text has none at all, so any real NUL is either UTF-16 or binary,
and binary is rejected further down.
"""


@dataclass(frozen=True)
class DecodedText:
    """A file's text, and what it took to get it."""

    text: str
    encoding: str
    lossy: bool = False
    """True if any byte could not be represented and was replaced. Worth reporting: it means the
    passage shown to the user is not quite the file."""

    binary: bool = False
    """True if the bytes do not look like text at all. Such a file is skipped, never indexed."""


@dataclass(frozen=True)
class WalkedFile:
    """One file the walk decided about, whether or not it will be read."""

    root_path: Path
    path: Path
    skip_reason: str = ""
    """Non-empty means "do not read this": a wrong extension, a link, a file over the size cap."""


def _nul_ratio(data: bytes) -> float:
    sample = data[:_SNIFF_BYTES]
    if not sample:
        return 0.0
    return sample.count(0) / len(sample)


def looks_binary(data: bytes) -> bool:
    """Whether these bytes are not text, by the standard NUL heuristic plus a control-byte ratio.

    A BOM has already been consumed by the time `decode_bytes` calls this, and BOM-less UTF-16 has
    already been tried, so a NUL byte here really does mean binary rather than "wide characters".
    """
    if not data:
        return False
    sample = data[:_SNIFF_BYTES]
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    control = sum(1 for byte in sample if byte < 9 or 13 < byte < 32)
    return control / len(sample) > 0.3


def decode_bytes(data: bytes) -> DecodedText:
    """Decode file bytes to text, deciding along the way whether they are text at all.

    Never raises and never returns an empty string for a non-empty file: the last rung decodes
    arbitrary bytes as UTF-8 with replacement characters, which is the only way to guarantee this
    cannot fail on content the caller has no way to predict.

    Binary detection lives here rather than in `read_text_file` so there is one place that decides. The
    order matters and is the whole trick: a UTF-16 BOM is checked *first*, because UTF-16 text is half
    NUL bytes and the usual "a NUL means binary" heuristic would reject exactly the file a Windows user
    is most likely to point MJ at. A BOM-less UTF-16 file is caught by the NUL-parity guess further
    down. Only after both of those is a NUL byte taken as evidence of binary.
    """
    if not data:
        return DecodedText(text="", encoding="empty")

    for bom, encoding in BOM_ENCODINGS:
        if data.startswith(bom):
            try:
                text = data.decode(encoding)
            except (UnicodeDecodeError, LookupError):
                break
            # A declared BOM is trusted: whatever else the bytes look like, this is text in that
            # encoding, and refusing it would drop the most common Windows file there is.
            return DecodedText(text=text, encoding=encoding)

    # BOM-less UTF-16, before any binary test. The BOM is optional, so a file can be UTF-16 and still
    # start with 'h\x00e\x00' - and the ordinary "a NUL means binary" rule would throw away exactly the
    # file a Windows user is most likely to point MJ at. Tried by NUL parity, and only accepted if the
    # result has no NULs left, so real binary cannot sneak through here.
    if _nul_ratio(data) >= _NUL_RATIO_FOR_UTF16:
        for encoding in ("utf-16-le", "utf-16-be"):
            try:
                text = data.decode(encoding)
            except UnicodeDecodeError:
                continue
            if "\x00" not in text:
                return DecodedText(text=text, encoding=encoding)

    if looks_binary(data):
        return DecodedText(text="", encoding="binary", binary=True)

    try:
        return DecodedText(text=data.decode("utf-8"), encoding="utf-8")
    except UnicodeDecodeError:
        pass

    try:
        # cp1252 is what Windows has used for legacy text since it dropped Latin-1's undefined bytes.
        # Five byte values are undefined even here, hence the final fallback.
        return DecodedText(text=data.decode("cp1252"), encoding="cp1252")
    except UnicodeDecodeError:
        pass

    return DecodedText(text=data.decode("utf-8", errors="replace"), encoding="utf-8-replace", lossy=True)


def read_text_file(path: Path, *, max_bytes: int | None = None) -> DecodedText:
    """Read one file and decode it. Raises `OSError` if the file cannot be opened at all.

    The size check is here rather than at the caller because it is the same "this file is not for us"
    decision as "this file is binary", and both belong to the reader.
    """
    size = path.stat().st_size
    if max_bytes is not None and size > max_bytes:
        return DecodedText(text="", encoding="too-large", binary=True)
    with path.open("rb") as handle:
        data = handle.read()
    return decode_bytes(data)


# ------------------------------------------------------------------ the boundary


def resolve_roots(paths: Sequence[str | Path]) -> list[Path]:
    """Resolve configured roots, dropping duplicates case-insensitively on Windows and keeping order.

    A root is resolved rather than used as given, so the boundary is the folder's *real* location. If
    the user points at a symlinked folder, that is the folder they meant - and a link *inside* it
    pointing elsewhere is then caught by the containment check below.
    """
    roots: list[Path] = []
    seen: set[str] = set()
    for item in paths:
        try:
            resolved = Path(item).expanduser().resolve()
        except OSError:
            continue
        key = str(resolved).casefold() if os.name == "nt" else str(resolved)
        if key in seen:
            continue
        seen.add(key)
        roots.append(resolved)
    return roots


def is_within_roots(path: Path, roots: Sequence[Path]) -> bool:
    """Whether a resolved path lies inside one of the resolved roots.

    The check that matters. `resolve()` has already been applied to `path`, so a symlink or junction
    anywhere in it has been followed; all that is left is to compare against the resolved roots. On
    Windows the comparison is case-insensitive, because `C:\\Notes` and `c:\\NOTES` are one folder and
    a case-sensitive test would reject a perfectly legitimate file.

    A file is inside a root when it *is* the root path's descendant. A root that happens to be a file
    itself contains nothing, so `relative_to` must succeed and produce at least one part.
    """
    try:
        resolved = path.resolve()
    except OSError:
        return False
    for root in roots:
        try:
            relative = resolved.relative_to(root)
        except ValueError:
            continue
        if relative.parts:
            return True
    return False


def is_indexable(path: Path, extensions: frozenset[str] | set[str]) -> bool:
    """Whether the file's name is one this indexer reads, by extension only.

    Extension and not content sniffing on purpose: `.py` and `.md` and `.json` are the formats the
    corpus is, and sniffing would drag in `.pdf` (which this project has no parser for) and any
    binary blob that happens to decode as text. A file with no recognised extension is skipped, and
    reported as skipped rather than silently.
    """
    return path.suffix.lower() in extensions


def walk_root(root: Path, extensions: frozenset[str] | set[str]) -> Iterator[WalkedFile]:
    """Every file under one root, with the ones that must not be read already marked.

    `followlinks=False` stops the walk descending into a linked directory, but `os.walk` still lists
    such directories in `dirnames`; they are pruned in place so a symlinked folder is not reported as
    a folder of unreadable files. Directory symlinks and file symlinks are both dropped - a link is
    not a file inside the root, and a link out of the root is exactly what this must not follow.

    A root that does not exist yields nothing at all rather than raising: a mistyped or unplugged
    folder is reported by the caller as an unreadable root, not as a crash.
    """
    if not root.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False, onerror=lambda _e: None):
        current = Path(dirpath)
        kept_dirs: list[str] = []
        for name in dirnames:
            candidate = current / name
            try:
                if candidate.is_symlink():
                    continue
            except OSError:
                continue
            kept_dirs.append(name)
        dirnames[:] = kept_dirs

        for name in sorted(filenames):
            path = current / name
            try:
                if path.is_symlink():
                    yield WalkedFile(root, path, "symlink")
                    continue
            except OSError:
                yield WalkedFile(root, path, "unreadable")
                continue
            if not is_indexable(path, extensions):
                yield WalkedFile(root, path, f"extension {path.suffix or '(none)'} not indexed")
                continue
            yield WalkedFile(root, path)