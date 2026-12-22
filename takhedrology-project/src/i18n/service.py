"""Translation service — resolves string keys to translated text.

Usage::

    from src.i18n import t, get_service

    # In a handler:
    msg = t(Keys.WELCOME_MESSAGE, lang="ar")
    btn = t(Keys.MENU_DRUGS, lang="en")

    # Get the service directly for more control:
    svc = get_service()
    msg = svc.translate(Keys.WELCOME_MESSAGE, lang="ar")
"""

from __future__ import annotations

import logging
from typing import Any

from src.i18n.loader import flat_keys, load_translations

logger = logging.getLogger(__name__)

SUPPORTED_LANGUAGES = ("en", "ar")
DEFAULT_LANGUAGE = "en"


class TranslationService:
    """Loads all locales and provides key-based lookups with English fallback."""

    def __init__(self) -> None:
        self._cache: dict[str, dict[str, str]] = {}
        self._load_all()

    # ── Internal ─────────────────────────────────────────────────────

    def _load_all(self) -> None:
        for lang in SUPPORTED_LANGUAGES:
            raw = load_translations(lang)
            self._cache[lang] = flat_keys(raw)
        logger.info(
            "Loaded %d languages: %s",
            len(self._cache),
            ", ".join(self._cache),
        )

    def reload(self) -> None:
        """Hot-reload all locale files (for development)."""
        self._cache.clear()
        self._load_all()

    # ── Public API ───────────────────────────────────────────────────

    def translate(
        self,
        key: str,
        lang: str | None = None,
        **kwargs: Any,
    ) -> str:
        """Return the translated string for *key*.

        Resolution order:
            1. Exact match in requested language
            2. Exact match in English (fallback)
            3. The raw key itself (last resort)

        Args:
            key:    Dot-separated translation key (e.g. ``"menu.drugs"``).
            lang:   ISO 639-1 language code. Falls back to English.
            **kwargs:  Variables for ``str.format()`` interpolation.

        Returns:
            Translated and interpolated string.
        """
        lang = lang if lang in self._cache else DEFAULT_LANGUAGE
        text = self._cache.get(lang, {}).get(key)

        # English fallback
        if text is None and lang != DEFAULT_LANGUAGE:
            text = self._cache.get(DEFAULT_LANGUAGE, {}).get(key)

        # Last resort: return the key itself so missing strings are visible
        if text is None:
            logger.warning("Missing translation key: %s (lang=%s)", key, lang)
            return key

        if kwargs:
            try:
                text = text.format(**kwargs)
            except (KeyError, IndexError):
                logger.warning(
                    "Interpolation failed for key=%s lang=%s kwargs=%s", key, lang, kwargs
                )
        return text

    def get_supported_languages(self) -> list[str]:
        """Return list of language codes with loaded translations."""
        return list(self._cache.keys())


# ── Module-level singleton ──────────────────────────────────────────

_service: TranslationService | None = None


def get_service() -> TranslationService:
    """Return (and lazily create) the global TranslationService."""
    global _service  # noqa: PLW0603
    if _service is None:
        _service = TranslationService()
    return _service


def t(key: str, lang: str | None = None, **kwargs: Any) -> str:
    """Convenience shorthand for ``get_service().translate(...)``."""
    return get_service().translate(key, lang=lang, **kwargs)
