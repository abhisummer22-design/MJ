"""Database engine and session management for MJ Engine persistence."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

import mj.persistence.models  # noqa: F401 Ensure all models are registered on Base.metadata
from mj.core.config import Settings, get_settings
from mj.core.logging import get_logger
from mj.persistence.base import Base
from mj.persistence.models.memory_audit import install_append_only_triggers

logger = get_logger("mj.persistence.database")


class DatabaseManager:
    """Manages SQLAlchemy AsyncEngine and session lifecycle."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self._ensure_directory(database_url)
        connect_args = {}
        if "sqlite" in self.database_url:
            connect_args = {"timeout": 30}

        self.engine: AsyncEngine = create_async_engine(
            self.database_url,
            echo=False,
            future=True,
            connect_args=connect_args,
        )
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            bind=self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

    def _ensure_directory(self, db_url: str) -> None:
        """Create parent directory for file-based SQLite databases if needed."""
        if "sqlite" in db_url:
            # Handle sqlite+aiosqlite:///./data/mj.db or relative/absolute path
            clean_path = db_url.split(":///")[-1]
            if clean_path and clean_path != ":memory:":
                db_file = Path(clean_path).resolve()
                db_file.parent.mkdir(parents=True, exist_ok=True)

    async def init_db(self) -> None:
        """Initialize database schema, creating tables if they do not exist."""
        logger.info("Initializing persistence database schema...")
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            if "sqlite" in self.database_url:
                await conn.run_sync(self._add_missing_sqlite_columns)
                # Not a column, so the additive ALTER path above does not cover it: the append-only
                # triggers that make the memory audit log impossible to erase have to be put on an
                # existing database too, and doing it here means they are in place before anything can
                # write to that table.
                await conn.run_sync(install_append_only_triggers)
        logger.info("Database schema initialization completed.")

    @staticmethod
    def _add_missing_sqlite_columns(sync_conn: object) -> None:
        """Additive-only safety net for schema changes on an existing database file.

        create_all() only creates missing TABLES; it never alters a table that already
        exists from an older version of a model. This project has no formal migration
        system, so new nullable columns are added here individually. Skipped entirely
        for a table that doesn't exist yet - create_all() above already created it with
        every current column.
        """
        from sqlalchemy import text

        existing_columns = {
            row[1]
            for row in sync_conn.execute(text("PRAGMA table_info(memories)")).fetchall()  # type: ignore[attr-defined]
        }
        if existing_columns and "embedding" not in existing_columns:
            sync_conn.execute(text("ALTER TABLE memories ADD COLUMN embedding JSON"))  # type: ignore[attr-defined]

        # The document index's manifest, same story: a database created before the document tables
        # existed has no `indexed_files` at all (create_all above just made it), and one created while
        # `indexed_files` existed but before this column does need the column added. The `embedding`
        # name is deliberately not reused here - these are two unrelated columns in two unrelated
        # tables, and this file deliberately does not drop or rewrite anything that already exists.
        document_columns = {
            row[1]
            for row in sync_conn.execute(text("PRAGMA table_info(indexed_files)")).fetchall()  # type: ignore[attr-defined]
        }
        if document_columns and "chunker_signature" not in document_columns:
            sync_conn.execute(  # type: ignore[attr-defined]
                text("ALTER TABLE indexed_files ADD COLUMN chunker_signature VARCHAR(128) NOT NULL DEFAULT ''")
            )

    async def close(self) -> None:
        """Dispose of database engine connections cleanly."""
        logger.info("Disposing database connections...")
        await self.engine.dispose()
        logger.info("Database resources successfully disposed.")

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Async context manager providing an isolated AsyncSession."""
        async with self.session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()


_db_manager_instance: DatabaseManager | None = None


def get_db_manager(settings: Settings | None = None) -> DatabaseManager:
    """Retrieve or create the global DatabaseManager singleton."""
    global _db_manager_instance
    if _db_manager_instance is None:
        app_settings = settings or get_settings()
        _db_manager_instance = DatabaseManager(database_url=app_settings.DATABASE_URL)
    return _db_manager_instance


async def init_database(settings: Settings | None = None) -> DatabaseManager:
    """Initialize database engine and create tables."""
    manager = get_db_manager(settings)
    await manager.init_db()
    return manager


async def close_database() -> None:
    """Close and dispose of database resources."""
    global _db_manager_instance
    if _db_manager_instance is not None:
        await _db_manager_instance.close()
        _db_manager_instance = None


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """Dependency provider yielding an AsyncSession per request."""
    manager = get_db_manager()
    async with manager.session() as session:
        yield session
