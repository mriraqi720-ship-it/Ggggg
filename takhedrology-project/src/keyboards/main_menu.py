"""Main menu keyboard for Takhedrology bot."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.i18n import Keys, t


def get_main_menu_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """Create the main menu keyboard.

    Args:
        lang: ISO 639-1 language code for button labels.

    Returns:
        InlineKeyboardMarkup with translated main menu buttons.
    """
    keyboard = [
        [InlineKeyboardButton(t(Keys.MENU_DRUGS, lang=lang), callback_data="module:drugs")],
        [
            InlineKeyboardButton(
                t(Keys.MENU_VENTILATOR, lang=lang), callback_data="module:ventilator"
            ),
        ],
        [
            InlineKeyboardButton(t(Keys.MENU_AIRWAY, lang=lang), callback_data="module:airway"),
        ],
        [
            InlineKeyboardButton(
                t(Keys.MENU_PROTOCOLS, lang=lang), callback_data="module:protocols"
            ),
        ],
        [
            InlineKeyboardButton(t(Keys.MENU_LECTURES, lang=lang), callback_data="module:lectures"),
        ],
        [
            InlineKeyboardButton(t(Keys.MENU_MCQ, lang=lang), callback_data="module:mcq"),
            InlineKeyboardButton(
                t(Keys.MENU_CALCULATORS, lang=lang), callback_data="module:calculators"
            ),
        ],
        [
            InlineKeyboardButton(t(Keys.SEARCH_TITLE, lang=lang), callback_data="search"),
            InlineKeyboardButton(
                t(Keys.MENU_BOOKMARKS, lang=lang), callback_data="module:bookmarks"
            ),
        ],
        [
            InlineKeyboardButton(t(Keys.MENU_PROFILE, lang=lang), callback_data="module:profile"),
            InlineKeyboardButton(t(Keys.MENU_SETTINGS, lang=lang), callback_data="settings"),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)
