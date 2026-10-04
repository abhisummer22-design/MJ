"""Whether a file operation's source names one file, or a whole location.

`system.file_operations` is one tool for four operations, and the policy already asks about two of
them by their own rules: a delete always asks, and so does an overwrite. This is the question those
two do not answer for the other three, and the answer is not "which operation was named". Copying
`report.pdf` to `report.bak` is ordinary work somebody means. Copying `C:\\Users` to `D:\\` is not
something anybody should be one word away from, and both arrive as `operation: copy`. What separates
them is how much of the disk the source stands for, so that is what is asked here.

**The rule: a source is bulk unless it can be shown to name a single file.** Three independent
reasons it cannot, and all three are load-bearing because each covers a case the others miss:

1. **The text cannot be one file.** A wildcard, or a trailing separator, names a folder's contents
   rather than a file, whether or not that folder is there. A stat cannot answer these - and has to,
   because a source that does not exist is a no-op the validator rejects, so the shape still has to
   be the thing that decides. `C:\\Users\\me\\Documents\\` is both a trailing separator and a
   directory; `C:\\nowhere\\everything\\` is only the first.
2. **The text names a whole location.** A drive root, a users directory, a folder directly inside
   one, and anything at or above the user's own home folder - which is the principled form of "a user
   profile root", since that folder holds everything of yours. Decided from the text alone, so a
   profile root is still recognised on a machine this code is not running on, and so `%USERPROFILE%`
   is recognised without knowing the username. Deliberately *not* "one component below a drive root":
   that reads `C:\\report.pdf` - one ordinary file at the root of a drive - as a whole location, and
   every broad folder that really exists is caught by rule 3 anyway.
3. **It is a directory.** The ground truth, and the only rule that can tell `Documents\\2024-Q3` -
   a folder, where moving it moves the whole tree - from `Documents\\README`, a file with no
   extension where copying it is ordinary work. The two are indistinguishable by shape, and guessing
   from the extension gets the second one wrong, which is the false positive that teaches a user to
   click through prompts.

**The expansion is the validator's, deliberately.** `FileOperationValidator.resolve_path` runs
`expandvars` then `expanduser` before anything touches the disk, so by the time a path is used
`%USERPROFILE%` and `~\\Documents` have already become the real folders. A check on the raw text
misses both, and `%USERPROFILE%` is exactly how a document names a user's home folder without
knowing the username.

**Fails towards asking, but only where the text is genuinely ambiguous.** An absent source and an
empty one are not bulk: there is nothing to read. A path Windows cannot even be asked about is not
bulk either, because it is not a location - and the validator refuses it on its own terms.

This answers breadth and nothing else. Whether a delete or an overwrite is asked about is decided by
the rules that already own those questions.
"""

from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath
from typing import Any, Final

from mj.tools.system.files.models import SOURCE_ARGUMENT_KEYS

_WILDCARDS: Final[str] = "*?"
"""Characters Windows forbids in a filename, so finding one means the text is a pattern, not a path.

`?` is here as well as `*` for the same reason: both are refused downstream as literal names, so a
source containing either describes a set of files however it is later resolved.
"""

_SEPARATORS: Final[str] = "\\/"
"""A file name never ends in one of these, so a source that does is naming a folder's contents."""

_EXTENDED_PREFIXES: Final[tuple[str, ...]] = ("\\\\?\\", "\\\\.\\")
"""Windows' extended-length and device prefixes, removed before anything is read off a path: they name
no location of their own, so `\\\\?\\C:\\Users\\me` and `C:\\Users\\me` are one folder and have to
compare equal, and the `?` in the first of them is not a wildcard."""

_NOT_A_FILENAME: Final[frozenset[str]] = frozenset({"", ".."})
"""The sources with no filename component of their own: a bare anchor such as `C:\\` or `//server/share`,
a bare relative anchor such as `.`, and the parent directory. The last is refused by the validator's
traversal check before it can run, and reads as a folder either way."""


def file_source_is_bulk(arguments: dict[str, Any] | None) -> bool:
    """Whether this call's source stands for a folder or a whole location rather than one named file.

    Reads the source out of the same argument spellings `FileOperationArgs` accepts, in the same
    order, so a call that names its source `target` or `path` is judged on the source it will really
    use rather than on one that was never read.
    """
    raw = _raw_source(arguments)
    if not raw:
        return False

    text = _as_resolved_text(raw)
    if not text:
        return False

    if any(mark in text for mark in _WILDCARDS):
        return True
    if text[-1] in _SEPARATORS:
        return True

    pure = PureWindowsPath(text)
    if pure.name in _NOT_A_FILENAME:
        return True
    if _names_a_whole_location(text, pure):
        return True
    return _is_a_directory(text)


def _raw_source(arguments: dict[str, Any] | None) -> str:
    """The first spelling of `source` this call actually carries, or nothing.

    The `or` chain the model validator used, written as a loop over the shared key list: the first
    key whose value is not empty, falsy or None, which is what `or` would have settled on too.
    """
    for key in SOURCE_ARGUMENT_KEYS:
        value = (arguments or {}).get(key)
        if value:
            return str(value)
    return ""


def _as_resolved_text(raw: str) -> str:
    """The text the validator will resolve, trimmed and expanded exactly as it will expand it.

    Same order on purpose: `expanduser` runs second here and there, so `%USERPROFILE%\\Documents` is
    judged as the folder it becomes rather than as the literal string it was written as.

    The Windows prefixes come off here rather than being left for each check to cope with, and the
    reason is a specific trap: `\\\\?\\` contains a literal `?`, so an extended-length path checked for
    wildcards before the prefix was removed read as a pattern and came out bulk. Every one of them
    did - `\\\\?\\C:\\Users\\me\\Documents\\report.pdf` included, which is one named file.
    """
    expanded = os.path.expanduser(os.path.expandvars(raw.strip().strip("'\"`")))
    return _strip_windows_prefix(expanded)


def _strip_windows_prefix(text: str) -> str:
    """Drop the `\\\\?\\` and `\\\\.\\` prefixes, which name no location of their own."""
    for prefix in _EXTENDED_PREFIXES:
        if text.startswith(prefix):
            return text[len(prefix) :]
    return text


def _names_a_whole_location(text: str, pure: PureWindowsPath) -> bool:
    """Whether the path names a users directory, or the user's own home folder or an ancestor of it.

    Two facts about where Windows puts people's files, rather than a list of folders that have caused
    trouble. Both are decided from the text alone, so a profile root is still recognised on a machine
    this code is not running on, and so `%USERPROFILE%` is recognised without knowing the username.

    **Not "one component below a drive root".** That also reads `C:\\Users` and `\\server\\share\\team`
    correctly, and it reads `C:\\report.pdf` - one ordinary file sitting at the root of a drive - as a
    whole location. Every broad folder that really exists is caught by the directory check in
    `file_source_is_bulk`, which is the ground truth; the only thing worth deciding from the text is a
    location that may not be there to be asked about, and these two are what that is.

    **These two are each other's backstop on a machine whose profiles live in `C:\\Users`,** which is
    most of them: there, a profile root is also a folder directly inside a users directory, so neither
    rule has a case the other does not. That redundancy is the reason both are here rather than one -
    a redirected or relocated profile is the case only the second reaches, and deleting it as
    redundant on a `C:\\Users` machine would lose it silently. `test_a_profile_root_that_is_not_under_a
    _users_folder_is_still_bulk` exists to make that case visible on any machine.
    """
    return _is_a_users_location(pure) or _is_at_or_above_home(text)


def _is_a_users_location(pure: PureWindowsPath) -> bool:
    """`C:\\Users`, or one folder directly inside it.

    `Users` is not on a list of scary directories: it is the parent of every profile on the machine,
    so this path is some account's entire home whatever the account is called. Bounded to one level
    because that is what a profile root is - `C:\\Users\\me\\Documents\\report.pdf` is a file in a
    folder, and reading it as a location would ask about every ordinary thing the user does.
    """
    parts = pure.parts
    if not 2 <= len(parts) <= 3:
        return False
    if not pure.anchor.rstrip("\\/").endswith(":"):
        return False
    return parts[1].casefold() == "users"


def _is_at_or_above_home(text: str) -> bool:
    """Whether the path is the user's home folder or one of its ancestors.

    Compared the other way round from the way it reads: the home folder has to be *inside* the path,
    not the path inside the home folder, or `C:\\Users\\me\\Documents` would count as being at or
    above home, and every ordinary folder in it would ask.
    """
    home = _normalised(str(Path.home()))
    if not home:
        return False
    candidate = _normalised(text)
    return home == candidate or home.startswith(candidate.rstrip(_SEPARATORS) + "\\")


def _normalised(text: str) -> str:
    """One spelling of a path, so the same folder compares equal however it was written."""
    return os.path.normcase(os.path.normpath(_strip_windows_prefix(text).replace("/", "\\")))


def _is_a_directory(text: str) -> bool:
    """Whether the source is a folder right now.

    `is_dir` follows symlinks and junctions, which is the answer that matters: a link to a folder
    moves the folder's contents. A source that is not a directory is not bulk even if it has no
    extension - that is the ordinary named file this whole rule has to leave alone.
    """
    try:
        return Path(text).is_dir()
    except (OSError, ValueError):
        # Not askable as a path at all: an embedded NUL, a reserved device name. It is not a location,
        # and `resolve_path` refuses it on its own terms. `Path.is_dir` swallows most of these itself,
        # so this is for the ones it re-raises - an unreachable network path, mainly - which would
        # otherwise take down the permission engine and with it the turn that asked.
        return False