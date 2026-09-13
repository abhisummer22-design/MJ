"""Ralph Safety Guard & PRD Validator for MJ.

Enforces execution restrictions:
1. Rejects execution if not on a `ralph/<task-name>` branch.
2. Forbids access to critical system layers (security, win32 tools, rust core, database schemas).
3. Halts after 3 consecutive iteration failures.
"""

import json
import fnmatch
import subprocess
import sys
from pathlib import Path

FORBIDDEN_PATTERNS = [
    "apps/mj-engine/mj/security/*",
    "apps/mj-engine/mj/tools/system/*",
    "apps/mj-engine/mj/persistence/models/*",
    "apps/desktop/src-tauri/*",
]

MAX_CONSECUTIVE_FAILURES = 3


def get_current_branch() -> str:
    try:
        res = subprocess.run(
            ["git", "branch", "--show-current"],
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()
    except Exception as e:
        print(f"[GUARD ERROR] Could not determine Git branch: {e}")
        return ""


def validate_story_safety(story: dict) -> list[str]:
    errors = []
    scope = story.get("scope", "")
    target_files = story.get("targetFiles", [scope])

    for target in target_files:
        norm_target = target.replace("\\", "/")
        for pattern in FORBIDDEN_PATTERNS:
            if fnmatch.fnmatch(norm_target, pattern):
                errors.append(f"Target '{target}' violates forbidden path rule: '{pattern}'")

    if not story.get("acceptanceCriteria"):
        errors.append("Story missing explicit acceptanceCriteria")

    if not story.get("verificationCommand"):
        errors.append("Story missing verificationCommand")

    if story.get("failures", 0) >= MAX_CONSECUTIVE_FAILURES:
        errors.append(
            f"Story exceeded maximum failure limit ({MAX_CONSECUTIVE_FAILURES}). Execution halted."
        )

    return errors


def main() -> int:
    print("==================================================")
    print("       MJ RALPH SAFETY GUARD VALIDATOR            ")
    print("==================================================")

    branch = get_current_branch()
    print(f"[*] Active Git Branch: {branch}")

    if not branch.startswith("ralph/"):
        print(
            f"[GUARD REFUSAL] Ralph autonomous execution is ONLY permitted on 'ralph/<task-name>' branches."
        )
        print(f"                Current branch is '{branch}'. Safe harness blocked execution.")
        return 1

    prd_path = Path("prd.json")
    if not prd_path.exists():
        print("[GUARD REFUSAL] prd.json not found.")
        return 1

    with open(prd_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    stories = data.get("stories", [])
    print(f"[*] Found {len(stories)} stories in prd.json")

    has_errors = False
    for story in stories:
        story_id = story.get("id", "UNKNOWN")
        errors = validate_story_safety(story)
        if errors:
            has_errors = True
            print(f"[SAFETY VIOLATION] Story {story_id}:")
            for err in errors:
                print(f"  - {err}")
        else:
            print(f"[SAFE] Story {story_id} passed safety validation.")

    if has_errors:
        print("\n[BLOCKED] One or more stories violated safety guardrails. Execution aborted.")
        return 1

    print("\n[PASSED] All stories conform to MJ safety constraints.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
