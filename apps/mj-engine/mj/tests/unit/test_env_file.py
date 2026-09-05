"""Unit tests for the .env file update helper."""

from pathlib import Path

from mj.core.env_file import update_env_file


def test_update_env_file_replaces_existing_key(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("APP_NAME=MJ\nAI_API_KEY=old-key\n", encoding="utf-8")

    update_env_file(env_path, {"AI_API_KEY": "new-key"})

    content = env_path.read_text(encoding="utf-8")
    assert "AI_API_KEY=new-key" in content
    assert "old-key" not in content
    assert "APP_NAME=MJ" in content


def test_update_env_file_appends_new_key(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("APP_NAME=MJ\n", encoding="utf-8")

    update_env_file(env_path, {"AI_GROQ_API_KEY": "gsk_test"})

    content = env_path.read_text(encoding="utf-8")
    assert "AI_GROQ_API_KEY=gsk_test" in content
    assert "APP_NAME=MJ" in content


def test_update_env_file_removes_key_on_none(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("APP_NAME=MJ\nAI_API_KEY=old-key\n", encoding="utf-8")

    update_env_file(env_path, {"AI_API_KEY": None})

    content = env_path.read_text(encoding="utf-8")
    assert "AI_API_KEY" not in content
    assert "APP_NAME=MJ" in content


def test_update_env_file_preserves_comments_and_blank_lines(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("# a comment\n\nAPP_NAME=MJ\n", encoding="utf-8")

    update_env_file(env_path, {"AI_API_KEY": "new-key"})

    content = env_path.read_text(encoding="utf-8")
    assert "# a comment" in content
    assert "AI_API_KEY=new-key" in content


def test_update_env_file_creates_file_if_missing(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"

    update_env_file(env_path, {"AI_API_KEY": "new-key"})

    assert env_path.exists()
    assert "AI_API_KEY=new-key" in env_path.read_text(encoding="utf-8")


def test_update_env_file_handles_multiple_keys_at_once(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("AI_API_KEY=old\nAI_GROQ_API_KEY=old-groq\n", encoding="utf-8")

    update_env_file(env_path, {"AI_API_KEY": "new", "AI_GROQ_API_KEY": None, "AI_GEMINI_API_KEY": "gem"})

    content = env_path.read_text(encoding="utf-8")
    assert "AI_API_KEY=new" in content
    assert "AI_GROQ_API_KEY" not in content
    assert "AI_GEMINI_API_KEY=gem" in content
