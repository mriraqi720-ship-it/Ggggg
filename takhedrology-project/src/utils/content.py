"""Global Content Formatting System for Takhedrology.

This module is THE single entry point for rich-text content capture and
rendering across every content type in the bot.  Any handler that needs to
save or display user-authored content should use these functions — they are
module-agnostic and do not know whether the content belongs to Drugs,
Airway, Protocols, Calculators, or any other section.

Pipeline overview
─────────────────
  Capture (admin sends a Telegram message)
  ─────────────────────────────────────────
  raw_text, text (stripped), entities (from update.message)
        │
        ▼
  capture_content(raw_text, text, entities)  →  stored string
        │
        ▼  (persisted in any column: TopicSection.section_data,
        │    AirwayTopic.rich_text, or any future model field)
        │
  Render (user views the content)
  ─────────────────────────────────────────
  render_stored_content(stored)  →  HTML string (Telegram-safe)
        │
        ▼  (sent with parse_mode="HTML")

The stored string is either:
  • plain text (no formatting entities), or
  • a JSON object ``{"text": ..., "entities": [...]}`` produced by
    ``encode_section_content`` in ``entity_utils``.

Both legacy plain-text records and modern JSON-encoded records are
supported transparently.
"""

from __future__ import annotations

import html
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from telegram import MessageEntity

from src.utils.entity_utils import (
    apply_entities_to_html,
    decode_section_content,
    encode_section_content,
    shift_entities_for_stripped,
)


def render_stored_content(stored: str | None) -> str:
    """Render a stored content string as Telegram-safe HTML.

    This is the universal read-side function.  It handles both plain-text
    and JSON-encoded (with entity formatting) stored values.

    Parameters
    ----------
    stored:
        The raw string from the database column (section_data, rich_text,
        or any other content column).

    Returns
    -------
    str
        HTML-safe string ready for ``parse_mode="HTML"``.

    Examples
    --------
    >>> render_stored_content("plain text")
    'plain text'
    >>> render_stored_content('{"text":"Hello","entities":[{"type":"bold","offset":0,"length":5}]}')
    '<b>Hello</b>'
    >>> render_stored_content(None)
    ''
    """
    if not stored:
        return ""

    stripped = stored.strip()
    if not stripped:
        return ""

    raw_text, entities = decode_section_content(stripped)
    if entities:
        return apply_entities_to_html(raw_text, entities)
    return html.escape(raw_text, quote=True)


def capture_content(
    raw_text: str | None,
    text: str,
    entities: list[MessageEntity] | None = None,
) -> str:
    """Capture content from a Telegram message for storage.

    This is the universal write-side function.  It takes the raw message
    text, the stripped version, and the Telegram entities, then produces
    a string suitable for persisting in any content column.

    Parameters
    ----------
    raw_text:
        The unmodified ``update.message.text`` — needed because Telegram
        computes entity offsets against this string.
    text:
        The stripped version (``raw_text.strip()``).
    entities:
        The ``update.message.entities`` list, or ``None``.

    Returns
    -------
    str
        A plain-text string (no entities) or a JSON-encoded string
        containing both text and entity data.
    """
    shifted = shift_entities_for_stripped(raw_text, text, entities or [])
    return encode_section_content(text, shifted)


__all__ = [
    "render_stored_content",
    "capture_content",
]
