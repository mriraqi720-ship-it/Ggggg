"""Telegram bot-command registration.

Implements Telegram's official "Bot Commands" feature — the suggestion list
that appears when a user types ``/``. Commands are registered once at bot
startup via ``set_my_commands`` and persisted server-side by Telegram, so the
suggestions survive bot restarts without any per-message work.

This module only registers the *suggestions*. It never grants access: the
``/admin`` handler keeps enforcing the existing ADMIN_IDS / role checks it
already had.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from telegram import BotCommand

from src.i18n import Keys, t

if TYPE_CHECKING:
    from typing import Any

#: Languages the command menu is localized into (default scope covers the rest).
COMMAND_LANGUAGES = ("ar",)


def get_bot_commands(lang: str = "en") -> list[BotCommand]:
    """Return the bot's suggestion-list commands for *lang*.

    See Also
    --------
    https://core.telegram.org/bots/api#setmycommands
    """
    return [
        BotCommand("start", t(Keys.COMMAND_START, lang=lang)),
        BotCommand("admin", t(Keys.COMMAND_ADMIN, lang=lang)),
    ]


async def register_bot_commands(bot: Any) -> None:
    """Register the command suggestions via the official ``set_my_commands``.

    The default scope is registered first (English), then per-language
    overrides for the supported locales.
    """
    await bot.set_my_commands(get_bot_commands("en"))
    for lang in COMMAND_LANGUAGES:
        await bot.set_my_commands(get_bot_commands(lang), language_code=lang)

