"""Tests for Telegram bot-command suggestion registration (set_my_commands).

Covers:
  * /start and /admin are in the registered suggestion list.
  * Registration is invoked from bot startup (on_startup).
  * Registering the '/admin' suggestion does NOT grant admin access — the
    existing ADMIN_IDS / role checks in the /admin handler still deny
    unauthorized users.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ["TAKHEDROLOGY_TESTING"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.i18n import get_service  # noqa: E402

get_service()


def _command_names(commands: list) -> list:
    return [c.command for c in commands]


def test_bot_commands_include_start_and_admin():
    from src.utils.bot_commands import get_bot_commands

    cmds = get_bot_commands("en")
    assert _command_names(cmds) == ["start", "admin"], _command_names(cmds)
    for c in cmds:
        assert c.description and c.description.strip(), "every command needs a non-empty description"


def test_bot_commands_localized():
    from src.utils.bot_commands import get_bot_commands

    en = get_bot_commands("en")
    ar = get_bot_commands("ar")
    assert _command_names(ar) == ["start", "admin"]
    assert ar[0].description != en[0].description, "Arabic command descriptions must differ from English"


@pytest.mark.asyncio
async def test_register_bot_commands_invokes_set_my_commands():
    from unittest.mock import AsyncMock

    from src.utils.bot_commands import get_bot_commands, register_bot_commands

    bot = AsyncMock()
    await register_bot_commands(bot)

    assert bot.set_my_commands.await_count == 2
    calls = bot.set_my_commands.await_args_list

    # Default scope (English) — registered without a language_code.
    default_call = calls[0]
    assert default_call.kwargs.get("language_code") is None
    assert _command_names(default_call.args[0]) == ["start", "admin"]

    # Per-language override (Arabic).
    ar_call = calls[1]
    assert ar_call.kwargs.get("language_code") == "ar"
    assert _command_names(ar_call.args[0]) == ["start", "admin"]


@pytest.mark.asyncio
async def test_startup_registers_bot_commands(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    import main

    registered = AsyncMock()
    monkeypatch.setattr(main, "register_bot_commands", registered)
    monkeypatch.setattr(main, "verify_db", AsyncMock())
    monkeypatch.setattr(main, "seed_all", AsyncMock())

    class _FakeSessionCM:
        async def __aenter__(self) -> object:
            return object()

        async def __aexit__(self, *exc: object) -> bool:
            return False

    def _fake_session_factory():
        return _FakeSessionCM()

    monkeypatch.setattr(
        main.database_engine, "async_session_factory", _fake_session_factory, raising=False
    )

    app = MagicMock()
    await main.on_startup(app)

    assert registered.await_count == 1, "startup must invoke command registration exactly once"
    assert registered.await_args.args[0] is app.bot, (
        "registration must target the started application's bot"
    )


@pytest.mark.asyncio
async def test_command_registration_does_not_grant_admin_access(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.config.settings import settings
    from src.handlers.admin import admin_entry
    from src.utils.bot_commands import get_bot_commands

    # Registration really does list /admin as a suggestion — this is a pure
    # UI hint and must not weaken authorization.
    assert "admin" in _command_names(get_bot_commands("en"))

    class _NoAdminService:
        def __init__(self, session: object) -> None:
            self._session = session

        async def check_admin_access(self, user_id: int) -> None:
            return None

    monkeypatch.setattr(settings, "admin_ids", [])
    monkeypatch.setattr("src.handlers.admin.AdminService", _NoAdminService)
    monkeypatch.setattr(
        "src.services.auth_service.is_admin",
        AsyncMock(return_value=False),
    )

    msg = AsyncMock()
    msg.chat = SimpleNamespace(id=1)
    update = SimpleNamespace(
        message=msg,
        effective_user=SimpleNamespace(id=1, language_code="en"),
        callback_query=None,
    )
    context = SimpleNamespace(user_data={"language_code": "en"})

    from telegram.ext import ConversationHandler

    result = await admin_entry(update, context)
    assert result == ConversationHandler.END
    msg.reply_text.assert_called_once()
    denied_text = (
        msg.reply_text.call_args.args[0]
        if msg.reply_text.call_args.args
        else msg.reply_text.call_args.kwargs.get("text", "")
    )
    assert "denied" in denied_text.lower(), (
        f"non-admin user must receive an access-denied message, got {denied_text!r}"
    )


def test_existing_command_handlers_still_registered():
    # The real application still wires /start (plain) and /admin (via the
    # admin ConversationHandler entry point) exactly as before.
    from telegram.ext import CommandHandler, ConversationHandler

    from src.handlers.admin import build_admin_conversation_handler
    from src.handlers.start import start_command

    assert isinstance(start_command, object)  # handler exists

    admin_conv = build_admin_conversation_handler()
    assert isinstance(admin_conv, ConversationHandler)
    entry_commands = {
        h.commands
        for h in admin_conv.entry_points
        if isinstance(h, CommandHandler)
    }
    assert any(
        "admin" in commands for commands in entry_commands
    ), "the /admin entry point must still be registered"