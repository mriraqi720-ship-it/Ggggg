"""Regression tests for the admin search-state leak fix.

Background: ``admin_area_search_go_callback`` sets
``context.user_data["admin_area_search_query"] = True`` to route the next
text message to ``_receive_area_search_query``.  The flag was only cleared
inside ``_receive_area_search_query`` — if the admin navigated away (Back,
Home, Cancel, area navigation) before typing text, the flag remained active
and the *next* unrelated text message was incorrectly routed as a search
query.

The same lifecycle bug existed for ``admin_search_users_query`` (Users search).

The fix adds ``_clear_text_routing_flags()`` and calls it from
``_nav_reset``, ``admin_back_callback``, and ``admin_area_callback`` so the
flags are always cleared when the admin leaves a text-entry flow.

This suite proves:

 1. Search flags are set when the respective search buttons are clicked.
 2. Back clears both flags.
 3. Home (cancel) clears both flags.
 4. Navigation to another admin area clears both flags.
 5. An unrelated subsequent text message is NOT routed into the abandoned
    search flow.
 6. A normal completed search still works (flag set → text received → flag
    cleared → results shown).
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

os.environ["TAKHEDROLOGY_TESTING"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


# ── Helpers ──────────────────────────────────────────────────────────


def _make_user_data() -> dict:
    """Return a fresh user_data dict (mimics context.user_data)."""
    return {}


def _make_context(user_data: dict | None = None) -> SimpleNamespace:
    ctx = SimpleNamespace(user_data=user_data if user_data is not None else _make_user_data())
    ctx.user_data.setdefault("admin_nav_stack", ["main"])
    return ctx


def _make_query(data: str, user_id: int = 1) -> SimpleNamespace:
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user_id),
        data=data,
        message=SimpleNamespace(chat=SimpleNamespace(id=1)),
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )


def _make_update(callback_query: SimpleNamespace | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        callback_query=callback_query,
        message=None,
    )


# ── Tests ────────────────────────────────────────────────────────────


class TestFlagSet:
    """Verify the search flags are correctly set by their respective callbacks."""

    def test_area_search_flag_set(self):
        from src.handlers.admin import admin_area_search_go_callback

        ctx = _make_context()
        query = _make_query("admin.area.search.go")
        update = _make_update(query)

        asyncio.run(admin_area_search_go_callback(update, ctx))
        assert ctx.user_data.get("admin_area_search_query") is True

    def test_users_search_flag_set(self):
        from src.handlers.admin import admin_users_search_start_callback

        ctx = _make_context()
        query = _make_query("admin.users.search")
        update = _make_update(query)

        asyncio.run(admin_users_search_start_callback(update, ctx))
        assert ctx.user_data.get("admin_search_users_query") is True


class TestBackClearsFlags:
    """Verify the Back button clears both search flags."""

    def test_back_clears_area_search_flag(self):
        from src.handlers.admin import admin_back_callback

        ctx = _make_context()
        ctx.user_data["admin_area_search_query"] = True

        # Set up nav stack so _nav_back has something to pop
        ctx.user_data["admin_nav_stack"] = ["main", "area_search"]

        query = _make_query("admin.back")
        update = _make_update(query)

        asyncio.run(admin_back_callback(update, ctx))
        assert "admin_area_search_query" not in ctx.user_data

    def test_back_clears_users_search_flag(self):
        from src.handlers.admin import admin_back_callback

        ctx = _make_context()
        ctx.user_data["admin_search_users_query"] = True
        ctx.user_data["admin_nav_stack"] = ["main", "area_users"]

        query = _make_query("admin.back")
        update = _make_update(query)

        asyncio.run(admin_back_callback(update, ctx))
        assert "admin_search_users_query" not in ctx.user_data

    def test_back_clears_both_flags(self):
        from src.handlers.admin import admin_back_callback

        ctx = _make_context()
        ctx.user_data["admin_area_search_query"] = True
        ctx.user_data["admin_search_users_query"] = True
        ctx.user_data["admin_nav_stack"] = ["main", "area_search"]

        query = _make_query("admin.back")
        update = _make_update(query)

        asyncio.run(admin_back_callback(update, ctx))
        assert "admin_area_search_query" not in ctx.user_data
        assert "admin_search_users_query" not in ctx.user_data


class TestHomeClearsFlags:
    """Verify Home (cancel) clears both search flags."""

    def test_cancel_clears_area_search_flag(self):
        from src.handlers.admin import admin_cancel

        ctx = _make_context()
        ctx.user_data["admin_area_search_query"] = True

        query = _make_query("back_to_menu")
        update = _make_update(query)

        asyncio.run(admin_cancel(update, ctx))
        assert "admin_area_search_query" not in ctx.user_data

    def test_cancel_clears_users_search_flag(self):
        from src.handlers.admin import admin_cancel

        ctx = _make_context()
        ctx.user_data["admin_search_users_query"] = True

        query = _make_query("back_to_menu")
        update = _make_update(query)

        asyncio.run(admin_cancel(update, ctx))
        assert "admin_search_users_query" not in ctx.user_data

    def test_nav_reset_clears_flags(self):
        from src.handlers.admin import _nav_reset

        ctx = _make_context()
        ctx.user_data["admin_area_search_query"] = True
        ctx.user_data["admin_search_users_query"] = True

        _nav_reset(ctx)
        assert "admin_area_search_query" not in ctx.user_data
        assert "admin_search_users_query" not in ctx.user_data


class TestAreaNavigationClearsFlags:
    """Verify navigating to another admin area clears both search flags."""

    def test_area_callback_clears_area_search_flag(self):
        from src.handlers.admin import admin_area_callback

        ctx = _make_context()
        ctx.user_data["admin_area_search_query"] = True

        query = _make_query("admin.area:content")
        update = _make_update(query)

        asyncio.run(admin_area_callback(update, ctx))
        assert "admin_area_search_query" not in ctx.user_data

    def test_area_callback_clears_users_search_flag(self):
        from src.handlers.admin import admin_area_callback

        ctx = _make_context()
        ctx.user_data["admin_search_users_query"] = True

        query = _make_query("admin.area:content")
        update = _make_update(query)

        asyncio.run(admin_area_callback(update, ctx))
        assert "admin_search_users_query" not in ctx.user_data


class TestStrayTextNotMisrouted:
    """Prove that after abandoning a search, a stray text message is NOT
    routed into the abandoned search handler."""

    def test_stray_text_after_area_search_abandon(self):
        from src.handlers.admin import admin_area_search_go_callback, admin_back_callback

        ctx = _make_context()

        # Step 1: Admin opens search → flag set
        query_go = _make_query("admin.area.search.go")
        asyncio.run(admin_area_search_go_callback(_make_update(query_go), ctx))
        assert ctx.user_data.get("admin_area_search_query") is True

        # Step 2: Admin presses Back → flag cleared
        ctx.user_data["admin_nav_stack"] = ["main", "area_search"]
        query_back = _make_query("admin.back")
        asyncio.run(admin_back_callback(_make_update(query_back), ctx))
        assert "admin_area_search_query" not in ctx.user_data

        # Step 3: admin_text_router should NOT route the stray text
        from src.handlers.admin import admin_text_router

        msg = SimpleNamespace(text="some random text", reply_text=AsyncMock())
        update = SimpleNamespace(message=msg, callback_query=None)
        result = asyncio.run(admin_text_router(update, ctx))
        # Should return MAIN_MENU without routing to any search handler
        from src.states.admin import AdminState
        assert result == AdminState.MAIN_MENU

    def test_stray_text_after_users_search_abandon(self):
        from src.handlers.admin import admin_back_callback, admin_users_search_start_callback

        ctx = _make_context()

        # Step 1: Admin opens users search → flag set
        query_search = _make_query("admin.users.search")
        asyncio.run(admin_users_search_start_callback(_make_update(query_search), ctx))
        assert ctx.user_data.get("admin_search_users_query") is True

        # Step 2: Admin presses Back → flag cleared
        ctx.user_data["admin_nav_stack"] = ["main", "area_users"]
        query_back = _make_query("admin.back")
        asyncio.run(admin_back_callback(_make_update(query_back), ctx))
        assert "admin_search_users_query" not in ctx.user_data

        # Step 3: admin_text_router should NOT route the stray text
        from src.handlers.admin import admin_text_router

        msg = SimpleNamespace(text="some random text", reply_text=AsyncMock())
        update = SimpleNamespace(message=msg, callback_query=None)
        result = asyncio.run(admin_text_router(update, ctx))
        from src.states.admin import AdminState
        assert result == AdminState.MAIN_MENU

    def test_stray_text_after_cancel(self):
        from src.handlers.admin import admin_area_search_go_callback, admin_cancel

        ctx = _make_context()

        # Admin opens search → flag set
        query_go = _make_query("admin.area.search.go")
        asyncio.run(admin_area_search_go_callback(_make_update(query_go), ctx))

        # Admin cancels → flag cleared
        query_cancel = _make_query("back_to_menu")
        asyncio.run(admin_cancel(_make_update(query_cancel), ctx))
        assert "admin_area_search_query" not in ctx.user_data

        # Stray text should not be misrouted
        from src.handlers.admin import admin_text_router

        msg = SimpleNamespace(text="hello", reply_text=AsyncMock())
        update = SimpleNamespace(message=msg, callback_query=None)
        result = asyncio.run(admin_text_router(update, ctx))
        from src.states.admin import AdminState
        assert result == AdminState.MAIN_MENU

    def test_stray_text_after_area_navigation(self):
        from src.handlers.admin import admin_area_callback, admin_area_search_go_callback

        ctx = _make_context()

        # Admin opens search → flag set
        query_go = _make_query("admin.area.search.go")
        asyncio.run(admin_area_search_go_callback(_make_update(query_go), ctx))

        # Admin navigates to Content area → flag cleared
        query_area = _make_query("admin.area:content")
        asyncio.run(admin_area_callback(_make_update(query_area), ctx))
        assert "admin_area_search_query" not in ctx.user_data

        # Stray text should not be misrouted
        from src.handlers.admin import admin_text_router

        msg = SimpleNamespace(text="hello", reply_text=AsyncMock())
        update = SimpleNamespace(message=msg, callback_query=None)
        result = asyncio.run(admin_text_router(update, ctx))
        from src.states.admin import AdminState
        assert result == AdminState.MAIN_MENU


class TestNormalSearchStillWorks:
    """Verify that a completed search flow (set → receive → clear) still works."""

    def test_area_search_complete_flow(self):
        from src.handlers.admin import admin_area_search_go_callback

        ctx = _make_context()

        # Step 1: Set the flag
        query_go = _make_query("admin.area.search.go")
        asyncio.run(admin_area_search_go_callback(_make_update(query_go), ctx))
        assert ctx.user_data.get("admin_area_search_query") is True

        # Step 2: Receive text → flag cleared, results shown
        from src.handlers.admin import _receive_area_search_query

        msg = SimpleNamespace(text="test query", reply_text=AsyncMock())
        update = SimpleNamespace(message=msg, callback_query=None)
        from src.states.admin import AdminState

        # Mock DB to avoid depending on the default engine/schema in isolation.
        with patch("src.handlers.admin.database_engine") as mock_eng:
            mock_session = AsyncMock()
            mock_service = AsyncMock()
            mock_service.search_topics = AsyncMock(return_value=[])
            with patch("src.handlers.admin.AdminService", return_value=mock_service):
                ctx_mgr = mock_eng.async_session_factory.return_value
                ctx_mgr.__aenter__ = AsyncMock(return_value=mock_session)
                ctx_mgr.__aexit__ = AsyncMock(return_value=False)
                result = asyncio.run(_receive_area_search_query(update, ctx))
        assert "admin_area_search_query" not in ctx.user_data
        assert result == AdminState.MAIN_MENU

    def test_users_search_complete_flow(self):
        from src.handlers.admin import admin_users_search_start_callback

        ctx = _make_context()

        # Step 1: Set the flag
        query_search = _make_query("admin.users.search")
        asyncio.run(admin_users_search_start_callback(_make_update(query_search), ctx))
        assert ctx.user_data.get("admin_search_users_query") is True

        # Step 2: Receive text → flag cleared (mock DB to avoid actual query)
        from src.handlers.admin import _receive_users_search_query

        msg = SimpleNamespace(text="test user", reply_text=AsyncMock())
        update = SimpleNamespace(message=msg, callback_query=None)
        from src.states.admin import AdminState

        with patch("src.handlers.admin.database_engine") as mock_eng:
            mock_session = AsyncMock()
            mock_service = AsyncMock()
            mock_service.search_users = AsyncMock(return_value=[])
            with patch("src.handlers.admin.AdminService", return_value=mock_service):
                ctx_mgr = mock_eng.async_session_factory.return_value
                ctx_mgr.__aenter__ = AsyncMock(return_value=mock_session)
                ctx_mgr.__aexit__ = AsyncMock(return_value=False)
                result = asyncio.run(_receive_users_search_query(update, ctx))
        assert "admin_search_users_query" not in ctx.user_data
        assert result == AdminState.MAIN_MENU


class TestCodeAssurance:
    """Verify the fix is in place at the code level."""

    def test_nav_reset_clears_text_flags(self):
        import inspect

        from src.handlers.admin import _nav_reset
        src = inspect.getsource(_nav_reset)
        assert "_clear_text_routing_flags" in src

    def test_back_callback_clears_text_flags(self):
        import inspect

        from src.handlers.admin import admin_back_callback
        src = inspect.getsource(admin_back_callback)
        assert "_clear_text_routing_flags" in src

    def test_area_callback_clears_text_flags(self):
        import inspect

        from src.handlers.admin import admin_area_callback
        src = inspect.getsource(admin_area_callback)
        assert "_clear_text_routing_flags" in src

    def test_clear_function_pops_both_flags(self):
        import inspect

        from src.handlers.admin import _clear_text_routing_flags
        src = inspect.getsource(_clear_text_routing_flags)
        assert "admin_area_search_query" in src
        assert "admin_search_users_query" in src
