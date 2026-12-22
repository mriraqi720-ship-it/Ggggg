"""Search keyboards for Takhedrology bot."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.i18n import Keys, t
from src.schemas.search import SearchResult
from src.services.search_service import MODULE_CONFIG


def get_search_module_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """Module selection keyboard for search.

    Shows each searchable module as a button.
    """
    modules = [
        ("drugs", Keys.SEARCH_MODULE_DRUGS),
        ("airway", Keys.SEARCH_MODULE_AIRWAY),
        ("ventilator", Keys.SEARCH_MODULE_VENTILATOR),
        ("protocols", Keys.SEARCH_MODULE_PROTOCOLS),
        ("lectures", Keys.SEARCH_MODULE_LECTURES),
    ]
    keyboard = [
        [InlineKeyboardButton(
            f"{MODULE_CONFIG[slug]['icon']} {t(label_key, lang=lang)}",
            callback_data=f"search_mod:{slug}",
        )]
        for slug, label_key in modules
    ]
    keyboard.append(
        [InlineKeyboardButton(t(Keys.COMMON_ALL, lang=lang), callback_data="search_mod:all")]
    )
    keyboard.append(
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")]
    )
    return InlineKeyboardMarkup(keyboard)


def get_search_results_keyboard(
    results: list[SearchResult],
    lang: str | None = None,
    module_slug: str | None = None,
) -> InlineKeyboardMarkup:
    """Results list keyboard.

    Each result becomes a button showing title + subtitle.
    Includes a "new search" and "back" button.
    """
    keyboard: list[list[InlineKeyboardButton]] = []

    for result in results:
        icon = MODULE_CONFIG.get(result.module, {}).get("icon", "📄")
        label = f"{icon} {result.title}"
        keyboard.append([
            InlineKeyboardButton(label, callback_data=f"topic_view:{result.id}")
        ])

    # Action row
    action_row: list[InlineKeyboardButton] = []
    action_row.append(
        InlineKeyboardButton(t(Keys.SEARCH_NEW, lang=lang), callback_data="search")
    )
    action_row.append(
        InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")
    )
    keyboard.append(action_row)

    return InlineKeyboardMarkup(keyboard)


def get_no_results_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """Keyboard shown when no results are found."""
    keyboard = [
        [InlineKeyboardButton(t(Keys.SEARCH_NEW, lang=lang), callback_data="search")],
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
    ]
    return InlineKeyboardMarkup(keyboard)
