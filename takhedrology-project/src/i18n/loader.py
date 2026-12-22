"""Translation loader — reads JSON locale files from disk."""

from __future__ import annotations

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

LOCALES_DIR = Path(__file__).parent / "locales"


def load_translations(language_code: str) -> dict[str, object]:
    """Load a single locale file and return its nested dict.

    Args:
        language_code: ISO 639-1 code, e.g. "en", "ar".

    Returns:
        Nested dict of translations, or empty dict on failure.
    """
    path = LOCALES_DIR / f"{language_code}.json"
    if not path.exists():
        logger.warning("Locale file not found: %s", path)
        return {}
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        logger.exception("Failed to load locale: %s", path)
        return {}


def flat_keys(d: dict, prefix: str = "") -> dict[str, str]:
    """Flatten a nested dict into dot-separated key → value pairs.

    Example:
        {"start": {"welcome": "Hello"}}  →  {"start.welcome": "Hello"}
    """
    items: dict[str, str] = {}
    for key, value in d.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            items.update(flat_keys(value, full_key))
        else:
            items[full_key] = str(value)
    return items
