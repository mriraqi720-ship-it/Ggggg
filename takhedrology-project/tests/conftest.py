"""Test fixtures for Takhedrology.

Provides an ``db_sessions`` fixture that yields an async SQLAlchemy session
compatible with ``async with`` blocks used in functional tests.
"""

import pytest
from src.core.database.engine import async_session_factory


@pytest.fixture
def db_sessions():
    """Return a new ``AsyncSession`` instance.

    The ``setup_db`` fixture in ``tests/test_functional.py`` uses this
    session as an async context manager::

        async with db_sessions as session:
            ...
    """
    return async_session_factory()
