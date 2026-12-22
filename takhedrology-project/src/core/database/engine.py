"""Database engine and session management."""

import logging
import os
from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.config import settings

logger = logging.getLogger(__name__)

# Create async engine
engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,
    future=True,
)

# Create async session factory
async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Get an async database session.

    Yields:
        AsyncSession: Database session

    Example:
        async for session in get_session():
            # Use session
            pass
    """
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def verify_db() -> None:
    """Verify database is available and report pending migrations.

    Does NOT create or alter any tables.
    Raises RuntimeError if database is unreachable.
    """
    # 1. Check basic connectivity
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as e:
        raise RuntimeError(f"Database connection failed: {e}") from e

    logger.info("Database connection verified")

    # 2. Check alembic migration status
    try:
        import subprocess
        import sys
        from pathlib import Path

        project_root = str(Path(__file__).resolve().parents[3])

        result = subprocess.run(
            [sys.executable, "-m", "alembic", "heads"],
            capture_output=True,
            text=True,
            cwd=project_root,
        )
        heads = result.stdout.strip()

        result = subprocess.run(
            [sys.executable, "-m", "alembic", "current"],
            capture_output=True,
            text=True,
            cwd=project_root,
        )
        current = result.stdout.strip()

        if heads and current and current != heads:
            logger.warning(
                "PENDING MIGRATIONS: current=%s, head=%s. "
                "Run: alembic upgrade head",
                current,
                heads,
            )
        elif not current:
            logger.warning(
                "No migration stamp found. Database may need: alembic upgrade head"
            )
        else:
            logger.info("Database schema is up to date (rev=%s)", current)

    except Exception as e:
        logger.warning("Could not check migration status: %s", e)


async def init_db_test() -> None:
    """Create all tables — ONLY for test environments.

    Never call this in production. Use alembic migrations instead.
    """
    if not os.getenv("TAKHEDROLOGY_TESTING"):
        raise RuntimeError(
            "init_db_test() must not be called in production. "
            "Set TAKHEDROLOGY_TESTING=1 or use alembic upgrade head."
        )

    async with engine.begin() as conn:
        import src.models  # noqa: F401 - registers all models
        from src.core.database.base import Base

        await conn.run_sync(Base.metadata.create_all)
    logger.info("Test database tables created")


async def close_db() -> None:
    """Close the database engine."""
    await engine.dispose()
