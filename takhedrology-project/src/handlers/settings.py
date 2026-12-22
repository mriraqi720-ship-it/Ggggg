"""Settings and language selection handlers."""

from __future__ import annotations

import logging

from telegram import CallbackQuery, Update
from telegram.ext import ContextTypes

import src.core.database.engine as database_engine
from src.i18n import Keys, t
from src.keyboards.settings import get_settings_keyboard, get_language_keyboard
from src.services.user_service import UserService

logger = logging.getLogger(__name__)


async def settings_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'settings' callback from main menu."""
    query = update.callback_query
    if not query or not query.from_user:
        return

    await query.answer()

    lang = _get_user_lang(query)
    keyboard = get_settings_keyboard(lang=lang)

    await query.edit_message_text(
        text=t(Keys.SETTINGS_TITLE, lang=lang),
        reply_markup=keyboard,
    )


async def language_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'settings.language' callback — show language picker."""
    query = update.callback_query
    if not query or not query.from_user:
        return

    await query.answer()

    lang = _get_user_lang(query)
    keyboard = get_language_keyboard(lang=lang)

    await query.edit_message_text(
        text=t(Keys.LANGUAGE_TITLE, lang=lang),
        reply_markup=keyboard,
    )


async def set_language_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'set_lang:XX' callback — persist new language choice."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()

    new_lang = query.data.replace("set_lang:", "")  # "set_lang:ar" → "ar"
    if new_lang not in ("en", "ar"):
        new_lang = "en"

    # Persist to database
    async with database_engine.async_session_factory() as session:
        svc = UserService(session)
        await svc.update_language(query.from_user.id, new_lang)

    # Update context for other handlers (search, etc.)
    context.user_data["language_code"] = new_lang

    # Show confirmation + main menu in new language
    keyboard = get_settings_keyboard(lang=new_lang)
    await query.edit_message_text(
        text=t(Keys.LANGUAGE_CONFIRMED, lang=new_lang),
        reply_markup=keyboard,
    )

    logger.info("User %s changed language to %s", query.from_user.id, new_lang)


async def settings_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'settings.back' — return to main menu."""
    query = update.callback_query
    if not query or not query.from_user:
        return

    await query.answer()

    lang = _get_user_lang(query)
    from src.keyboards.main_menu import get_main_menu_keyboard

    await query.edit_message_text(
        text=t(Keys.WELCOME_MESSAGE, lang=lang),
        parse_mode="Markdown",
        reply_markup=get_main_menu_keyboard(lang=lang),
    )


def _get_user_lang(query: CallbackQuery) -> str:
    """Extract language from the callback query's user."""
    lang = "en"
    if query.from_user and query.from_user.language_code:
        code = query.from_user.language_code[:2]
        if code in ("en", "ar"):
            lang = code
    return lang
