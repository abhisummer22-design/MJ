"""The agent guardrails (`.roomodes`) and the review rules (`.coderabbit.yaml`) have to reach a fresh clone.

Both files used to be listed in `.gitignore`, so git had never seen either: the 13 CRITICAL INVARIANTS every
agent on this repo is held to, and the blocking-findings list CodeRabbit reviews against, existed only on the
one machine that had them on disk. A fresh clone - which is what CI checks out and what any other developer or
agent is handed - had neither, so nothing was enforcing them outside this machine.

A `.gitignore` entry is silent when it is wrong: nothing fails, the file just quietly stops travelling. These
tests are the thing that fails instead.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
"""H:\\MJ - the working tree root, four levels up from apps/mj-engine/mj/tests/unit/."""

GUARDRAILS = (".roomodes", ".coderabbit.yaml")
"""The two files that must travel with the repo rather than live on one developer's disk."""


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=False
    )


def is_ignored(path: str) -> bool:
    """Whether a gitignore rule would exclude this path, whether or not it is already tracked.

    `--no-index` is the point of this helper. Once a file is tracked, plain `check-ignore` reports it as
    NOT ignored even when a rule still matches it, so the check that matters - "has someone put the name
    back in .gitignore?" - would silently pass. `--no-index` answers the rule question, not the index one.
    """
    return git("check-ignore", "-q", "--no-index", "--", path).returncode == 0


STILL_LOCAL = (".planning/notes.md", ".claude/settings.json", ".agents/agent.md", "node_modules/x", "target/x")
"""Scratch space that must stay ignored, probed by a path *inside* it.

A trailing-slash pattern like `.agents/` only matches a directory, and git cannot tell a pattern
succeeds from a path that does not exist - so the probe has to be a file path under the directory.
"""


@pytest.fixture(scope="module")
def inside_a_git_work_tree() -> None:
    # A source tarball or a vendored copy has no .git at all; `check-ignore` would then say "no" for
    # every path and this file would pass while proving nothing.
    if git("rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
        pytest.skip("not a git work tree, so there is nothing for the ignore rules to do")


@pytest.mark.parametrize("name", GUARDRAILS)
def test_agent_guardrails_are_not_gitignored(inside_a_git_work_tree: None, name: str) -> None:
    assert (REPO_ROOT / name).is_file(), f"{name} is not in the working tree at all"
    assert not is_ignored(name), f".gitignore excludes {name}, so a fresh clone would not have it"


@pytest.mark.parametrize("name", GUARDRAILS)
def test_agent_guardrails_are_tracked_or_staged(inside_a_git_work_tree: None, name: str) -> None:
    """Committed, or staged for the commit that is about to happen - both count; never "never seen"."""
    listed = git("ls-files", "--error-unmatch", "--", name).returncode == 0
    staged = git("diff", "--cached", "--name-only", "--diff-filter=A", "--", name).returncode == 0 and name in (
        git("diff", "--cached", "--name-only", "--diff-filter=A").stdout.split()
    )

    assert listed or staged, f"{name} is on disk but git has never been told about it"


def test_the_ignore_rules_that_were_kept_still_work(inside_a_git_work_tree: None) -> None:
    """The fix removed two lines, not the section: local agent scratch space is still ignored."""
    for probe in STILL_LOCAL:
        assert is_ignored(probe), f"{probe} should still be gitignored, and no longer is"
    for probe in GUARDRAILS:
        assert not is_ignored(probe), f"{probe} must not be ignored"


def test_the_guarded_invariants_are_actually_written_down(inside_a_git_work_tree: None) -> None:
    """A tracked file that has been emptied would pass every check above. It must still say something."""
    import json

    modes = json.loads((REPO_ROOT / ".roomodes").read_text(encoding="utf-8"))["customModes"]

    assert modes, ".roomodes declares no modes, so there is nothing to enforce"
    for mode in modes:
        assert "CRITICAL INVARIANTS" in mode["customInstructions"], f"mode {mode['slug']!r} lost its invariants"
    assert "base_branches" in (REPO_ROOT / ".coderabbit.yaml").read_text(encoding="utf-8")
