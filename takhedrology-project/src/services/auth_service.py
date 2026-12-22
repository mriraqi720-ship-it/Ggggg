"""Shared admin authorization.

The single source of truth for "is this Telegram user an admin?" across every
admin module (Admin Panel, Airway CMS, Gallery, Proto/content editor).

A user is an admin if EITHER:

  1. their ``telegram_id`` is in ``ADMIN_IDS`` (``settings.admin_id_set``), OR
  2. their database user role is ``"admin"`` (``User.is_admin``).

``ADMIN_IDS`` is checked first because it is a synchronous, environment-driven
override that requires no database and always wins (matching the original
``/admin`` behaviour). The database-role fallback then grants consistent access
to DB-role admins across every module.

All admin modules must use this one global check so that ADMIN_IDS and
database-role admins behave identically everywhere, and ordinary users are
always blocked.
"""

from __future__ import annotations

import logging

from src.config import settings
from src.repositories.admin_repository import AdminRepository

logger = logging.getLogger(__name__)


async def is_admin(user_id: int, session=None) -> bool:
    """Return ``True`` if ``user_id`` is an admin.

    Checks ``ADMIN_IDS`` first (fast, no database), then falls back to the
    user's database role. ``ADMIN_IDS`` always wins.

    ``session`` is optional: pass an already-open ``AsyncSession`` to avoid
    opening a second one when the caller is already inside a database block;
    otherwise a session is opened from ``database_engine.async_session_factory``.
    """
    if user_id in settings.admin_id_set:
        return True
    if session is None:
        import src.core.database.engine as database_engine

        async with database_engine.async_session_factory() as s:
            return await _db_role_admin(user_id, s)
    return await _db_role_admin(user_id, session)


async def _db_role_admin(user_id: int, session) -> bool:
    """Return ``True`` if the DB user for ``user_id`` has an admin role."""
    repo = AdminRepository(session)
    user = await repo.get_user_by_telegram_id(user_id)
    return bool(user and user.is_admin)
