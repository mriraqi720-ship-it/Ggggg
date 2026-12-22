"""Keyboards package for Takhedrology bot.

This package contains Telegram keyboard builders.
"""

from src.keyboards.main_menu import get_main_menu_keyboard
from src.keyboards.module import (
    get_module_topics_keyboard,
    get_placeholder_keyboard,
    get_topic_viewer_keyboard,
)
from src.keyboards.search import (
    get_no_results_keyboard,
    get_search_module_keyboard,
    get_search_results_keyboard,
)
from src.keyboards.settings import get_language_keyboard, get_settings_keyboard

__all__ = [
    "get_language_keyboard",
    "get_main_menu_keyboard",
    "get_module_topics_keyboard",
    "get_no_results_keyboard",
    "get_placeholder_keyboard",
    "get_search_module_keyboard",
    "get_search_results_keyboard",
    "get_settings_keyboard",
    "get_topic_viewer_keyboard",
]
