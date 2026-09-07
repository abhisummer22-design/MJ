"""Loading and saving user preferences, with an in-process cache.

Preferences are read on the hot path - every chat turn builds a system prompt from
them - so they are cached after the first read and the cache is dropped on write.
Reads fall back to defaults on any failure: a database problem must degrade MJ to its
shipped behaviour, never break the reply.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mj.core.logging import get_logger
from mj.persistence.models.preference import PREFERENCES_ROW_ID, PreferenceRecord, utc_now
from mj.preferences.models import UserPreferences

logger = get_logger("mj.preferences.store")

_cached: UserPreferences | None = None


def invalidate_cache() -> None:
    """Drop the cached preferences so the next read reloads them."""
    global _cached
    _cached = None


def cached_preferences() -> UserPreferences | None:
    """Return the cached preferences without touching the database, if loaded."""
    return _cached


async def load_preferences(db: AsyncSession | None = None) -> UserPreferences:
    """Return the stored preferences, falling back to defaults."""
    global _cached
    if _cached is not None:
        return _cached

    try:
        if db is not None:
            prefs = await _read(db)
        else:
            from mj.persistence.database import get_db_manager

            async with get_db_manager().session() as session:
                prefs = await _read(session)
    except Exception:
        logger.warning("Failed to load preferences; using defaults", exc_info=True)
        return UserPreferences()

    _cached = prefs
    return prefs


async def save_preferences(updates: dict[str, Any], db: AsyncSession | None = None) -> UserPreferences:
    """Merge `updates` into the stored preferences and return the new full set."""
    current = await load_preferences(db)
    merged = UserPreferences.model_validate({**current.model_dump(mode="json"), **updates})

    if db is not None:
        await _write(db, merged)
    else:
        from mj.persistence.database import get_db_manager

        async with get_db_manager().session() as session:
            await _write(session, merged)

    global _cached
    _cached = merged
    return merged


async def _read(db: AsyncSession) -> UserPreferences:
    result = await db.execute(select(PreferenceRecord).where(PreferenceRecord.id == PREFERENCES_ROW_ID))
    record = result.scalar_one_or_none()
    if record is None:
        return UserPreferences()
    # Unknown keys from an older or newer build are ignored, and anything missing takes
    # its default, so a stored document never has to match the current model exactly.
    return UserPreferences.model_validate(record.values_json or {})


async def _write(db: AsyncSession, prefs: UserPreferences) -> None:
    result = await db.execute(select(PreferenceRecord).where(PreferenceRecord.id == PREFERENCES_ROW_ID))
    record = result.scalar_one_or_none()
    if record is None:
        record = PreferenceRecord(id=PREFERENCES_ROW_ID)
        db.add(record)
    record.values_json = prefs.model_dump(mode="json")
    record.updated_at = utc_now()
    await db.flush()
