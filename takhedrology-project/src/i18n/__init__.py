"""Internationalization (i18n) package.

Provides translation services for all user-facing strings.

Usage::

    from src.i18n import t, Keys, get_service

    msg = t(Keys.WELCOME_MESSAGE, lang="ar")
    btn = t(Keys.MENU_DRUGS, lang="en")
"""

from src.i18n.keys import Keys
from src.i18n.service import (
    DEFAULT_LANGUAGE,
    SUPPORTED_LANGUAGES,
    TranslationService,
    get_service,
    t,
)

__all__ = [
    "DEFAULT_LANGUAGE",
    "Keys",
    "SUPPORTED_LANGUAGES",
    "TranslationService",
    "get_service",
    "t",
]
