"""Unit tests for user preferences: storage, prompt effect, and the API (Phase 6.6)."""

from collections.abc import Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

from mj.ai.prompt import build_chat_messages, build_system_prompt
from mj.core.config import Settings
from mj.main import create_app
from mj.persistence.database import DatabaseManager
from mj.preferences import (
    ReplyLanguage,
    ReplyStyle,
    UserPreferences,
    VoiceName,
    invalidate_cache,
    load_preferences,
    save_preferences,
)
from mj.voice.live_session import LiveVoiceSession, _format_language_block


@pytest_asyncio.fixture
async def db_manager():
    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    invalidate_cache()
    yield manager
    invalidate_cache()
    await manager.close()


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    settings = Settings(
        APP_NAME="MJ-Prefs-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
    )
    app = create_app(settings=settings)
    invalidate_cache()
    with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as c:
        yield c
    invalidate_cache()


# ==========================================
# Storage
# ==========================================


@pytest.mark.asyncio
async def test_defaults_apply_when_nothing_is_stored(db_manager: DatabaseManager):
    async with db_manager.session() as db:
        prefs = await load_preferences(db)

    assert prefs.reply_language == ReplyLanguage.AUTO
    assert prefs.reply_style == ReplyStyle.SHORT
    assert prefs.voice_name == VoiceName.KORE
    assert prefs.memory_capture_enabled is True


@pytest.mark.asyncio
async def test_saved_preferences_round_trip(db_manager: DatabaseManager):
    async with db_manager.session() as db:
        await save_preferences({"reply_language": "hindi", "voice_name": "Leda"}, db)

    invalidate_cache()
    async with db_manager.session() as db:
        prefs = await load_preferences(db)

    assert prefs.reply_language == ReplyLanguage.HINDI
    assert prefs.voice_name == VoiceName.LEDA
    # Untouched fields keep their defaults rather than being wiped by a partial update.
    assert prefs.reply_style == ReplyStyle.SHORT


@pytest.mark.asyncio
async def test_partial_update_preserves_other_values(db_manager: DatabaseManager):
    async with db_manager.session() as db:
        await save_preferences({"reply_style": "detailed"}, db)
        updated = await save_preferences({"memory_capture_enabled": False}, db)

    assert updated.reply_style == ReplyStyle.DETAILED
    assert updated.memory_capture_enabled is False


@pytest.mark.asyncio
async def test_unknown_stored_keys_are_ignored(db_manager: DatabaseManager):
    """A document written by a different build must not break loading."""
    from mj.persistence.models.preference import PREFERENCES_ROW_ID, PreferenceRecord

    async with db_manager.session() as db:
        db.add(
            PreferenceRecord(
                id=PREFERENCES_ROW_ID,
                values_json={"reply_style": "detailed", "some_removed_setting": 42},
            )
        )

    invalidate_cache()
    async with db_manager.session() as db:
        prefs = await load_preferences(db)

    assert prefs.reply_style == ReplyStyle.DETAILED


# ==========================================
# Effect on the text prompt
# ==========================================


def test_language_preference_changes_the_prompt_rule():
    english = build_system_prompt(preferences=UserPreferences(reply_language=ReplyLanguage.ENGLISH))
    auto = build_system_prompt(preferences=UserPreferences(reply_language=ReplyLanguage.AUTO))

    assert "Always reply in English" in english
    assert "Reply in the language the user wrote in" in auto
    assert "Always reply in English" not in auto


def test_style_preference_changes_the_prompt_rule():
    detailed = build_system_prompt(preferences=UserPreferences(reply_style=ReplyStyle.DETAILED))
    short = build_system_prompt(preferences=UserPreferences(reply_style=ReplyStyle.SHORT))

    assert "Give a complete answer" in detailed
    assert "Keep it short" in short


def test_build_chat_messages_threads_preferences_into_the_system_message():
    messages = build_chat_messages(
        fallback_user_text="hi",
        preferences=UserPreferences(reply_language=ReplyLanguage.HINDI),
    )

    assert messages[0].role == "system"
    assert "Always reply in Hindi" in messages[0].content


def test_default_prompt_is_unchanged_without_preferences():
    assert "Reply in the language the user wrote in" in build_system_prompt()


# ==========================================
# Effect on voice
# ==========================================


def test_voice_name_preference_selects_the_voice():
    session = LiveVoiceSession(session_id="s")

    config = session._build_config(preferences=UserPreferences(voice_name=VoiceName.AOEDE))

    assert config.speech_config.voice_config.prebuilt_voice_config.voice_name == "Aoede"


def test_voice_defaults_to_kore():
    session = LiveVoiceSession(session_id="s")

    config = session._build_config()

    assert config.speech_config.voice_config.prebuilt_voice_config.voice_name == "Kore"


def test_voice_language_block_is_empty_on_auto():
    """'auto' must add nothing: every extra sentence is prefill cost on every turn."""
    assert _format_language_block(ReplyLanguage.AUTO) == ""
    assert "English" in _format_language_block(ReplyLanguage.ENGLISH)


def test_voice_system_instruction_carries_the_language_preference():
    session = LiveVoiceSession(session_id="s")

    config = session._build_config(preferences=UserPreferences(reply_language=ReplyLanguage.ENGLISH))

    assert "English mein jawab do" in config.system_instruction


# ==========================================
# API
# ==========================================


def test_get_preferences_returns_defaults_and_options(client: TestClient):
    body = client.get("/preferences").json()

    assert body["preferences"]["reply_language"] == "auto"
    assert "hinglish" in body["options"]["reply_language"]
    assert "Kore" in body["options"]["voice_name"]


def test_update_preferences_applies_and_persists(client: TestClient):
    body = client.put("/preferences", json={"reply_style": "detailed"}).json()
    assert body["preferences"]["reply_style"] == "detailed"

    # Applied live: the next read sees it without a restart.
    assert client.get("/preferences").json()["preferences"]["reply_style"] == "detailed"


def test_update_rejects_an_invalid_value(client: TestClient):
    assert client.put("/preferences", json={"reply_language": "klingon"}).status_code == 422


def test_update_with_no_fields_is_rejected(client: TestClient):
    assert client.put("/preferences", json={}).status_code == 400


def test_preferences_require_auth():
    settings = Settings(APP_NAME="MJ-Prefs-Test", APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)

    with TestClient(app) as unauthenticated:
        assert unauthenticated.get("/preferences").status_code == 401
