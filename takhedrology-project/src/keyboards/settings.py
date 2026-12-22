"""Settings keyboards for Takhedrology bot."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.i18n import Keys, t


def get_settings_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """Settings menu keyboard.

    Args:
        lang: ISO 639-1 language code.

    Returns:
        InlineKeyboardMarkup for settings.
    """
    keyboard = [
        [InlineKeyboardButton(t(Keys.SETTINGS_LANGUAGE, lang=lang), callback_data="settings.language")],
        [InlineKeyboardButton(t(Keys.SETTINGS_BACK, lang=lang), callback_data="settings.back")],
    ]
    return InlineKeyboardMarkup(keyboard)


def get_language_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """Language selection keyboard.

    Args:
        lang: Current language code (to highlight selection).

    Returns:
        InlineKeyboardMarkup with language options.
    """
    keyboard = [
        [InlineKeyboardButton(t(Keys.LANGUAGE_EN, lang="en"), callback_data="set_lang:en")],
        [InlineKeyboardButton(t(Keys.LANGUAGE_AR, lang="ar"), callback_data="set_lang:ar")],
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="settings.back")],
    ]
    return InlineKeyboardMarkup(keyboard)
