"""Start command handler for Takhedrology bot."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import ContextTypes

import src.core.database.engine as database_engine
from src.i18n import Keys, t
from src.keyboards.main_menu import get_main_menu_keyboard
from src.services.user_service import UserService

logger = logging.getLogger(__name__)


def _resolve_language(update: Update) -> str:
    """Determine the user's language code.

    Resolution order:
        1. User's stored preference in DB (handled by caller)
        2. Telegram client language_code
        3. English fallback
    """
    user = update.effective_user
    if user and user.language_code:
        code = user.language_code[:2]  # "ar-EG" → "ar"
        if code in ("en", "ar"):
            return code
    return "en"


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start command.

    Registers new users or updates existing users,
    then shows the main menu in their language.
    """
    if not update.message or not update.effective_user:
        return

    user = update.effective_user
    lang = _resolve_language(update)

    try:
        async with database_engine.async_session_factory() as session:
            service = UserService(session)
            db_user, is_new = await service.get_or_create_user(
                telegram_id=user.id,
                username=user.username,
                first_name=user.first_name,
                last_name=user.last_name,
                language_code=lang,
            )

            # Sync role with ADMIN_IDS on every /start
            role_changed = await service.sync_admin_role(db_user)
            if role_changed:
                logger.info("Role synced for user %s", user.id)

            # Use stored language preference if user already existed
            if not is_new and db_user.language_code:
                lang = db_user.language_code

            if is_new:
                logger.info("New user registered: %s (%s) [lang=%s]", user.id, user.username, lang)

            # Store language in context for other handlers
            context.user_data["language_code"] = lang

            keyboard = get_main_menu_keyboard(lang=lang)

            await update.message.reply_text(
                t(Keys.WELCOME_MESSAGE, lang=lang),
                parse_mode="Markdown",
                reply_markup=keyboard,
            )

    except Exception:
        logger.exception("Error in start command")
        await update.message.reply_text(
            t(Keys.ERROR_GENERAL, lang=lang),
        )
