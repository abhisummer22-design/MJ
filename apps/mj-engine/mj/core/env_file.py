"""Small helper for updating individual KEY=value lines in a .env file in place."""

from pathlib import Path


def update_env_file(path: Path, updates: dict[str, str | None]) -> None:
    """Update, add, or remove KEY=value lines in a .env file.

    For each key in `updates`: a `None` value removes the line entirely, any
    other value replaces the existing line (or is appended if the key wasn't
    present). Every other line (comments, blanks, unrelated keys) is left
    untouched and in its original position.
    """
    remaining = dict(updates)
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    result: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            result.append(line)
            continue

        key = stripped.split("=", 1)[0].strip()
        if key in remaining:
            value = remaining.pop(key)
            if value is not None:
                result.append(f"{key}={value}")
            # value is None -> drop this line (key removed)
        else:
            result.append(line)

    for key, value in remaining.items():
        if value is not None:
            result.append(f"{key}={value}")

    path.write_text("\n".join(result) + "\n", encoding="utf-8")
