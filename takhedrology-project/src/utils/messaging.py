"""Shared Telegram messaging helpers for handlers."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from telegram import CallbackQuery, InlineKeyboardMarkup, Message
    from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)


def is_not_modified(exc: Exception) -> bool:
    """Whether an edit failure means the message content is already identical."""
    return "not modified" in str(exc).lower()


async def edit_or_resend_text(
    query: CallbackQuery,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    parse_mode: str | None = None,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    """Edit a message in place, replacing a media message with a text one.

    ``editMessageText`` cannot edit a media message (a photo has a caption,
    not text) and fails with "There is no text in the message to edit". When
    the source message is media, delete it and send a fresh text message so the
    navigation target is still reached instead of silently doing nothing.
    """
    message = query.message
    if message is None:
        return
    real_message = cast("Message", message)

    try:
        await query.edit_message_text(
            text=text,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
        )
        return
    except Exception as exc:
        if is_not_modified(exc):
            return
        logger.info(
            "editMessageText failed for %r (%s), resending as a text message",
            getattr(query, "data", None),
            exc,
        )

    try:
        await real_message.delete()
    except Exception:
        logger.warning("Failed to delete source media message before resend")
    try:
        await context.bot.send_message(
            chat_id=real_message.chat.id,
            text=text,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
        )
    except Exception:
        logger.exception("Failed to resend message as text")
