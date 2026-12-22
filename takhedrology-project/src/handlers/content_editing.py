"""Shared global content-editing workflow for every module.

The Drugs Topic Editor is the reference implementation of how this bot edits
user-authored rich text (see ``src/handlers/editor.py``). Every module that
lets an admin replace a stored text field — Drugs sections today, Airway
topic rich text now, and any future module — must route through the single
global pipeline:

    capture_content → encode/store → decode → render_stored_content

This module hosts the *only* place that builds the "here is the existing
content, send the replacement" prompt. Handlers supply the stored content
(or ``None``) plus a display title; the module renders the current content
with the global ``render_stored_content`` (both legacy plain text and
JSON-encoded entity records are supported transparently) and appends the
standard editor prompt. No module ships or registers its own rich-text
formatter or a separate editor.
"""

from __future__ import annotations

import html

from src.i18n import Keys, t
from src.utils.content import capture_content, render_stored_content

__all__ = [
    "build_content_edit_prompt",
    "capture_content",
    "render_stored_content",
]


def build_content_edit_prompt(
    *,
    title: str,
    stored: str | None,
    lang: str,
    prompt: str | None = None,
) -> str:
    """Build the universal ``existing content + edit prompt`` message.

    This is the single shared edit prompt used by the global topic editor
    (Drugs) and any other module (Airway, future modules). The current stored
    content is rendered through the global ``render_stored_content`` pipeline
    so plain text, formatted/entity records and legacy records all display
    identically to the read side.

    Parameters
    ----------
    title:
        Display title shown above the current content. Escaped for HTML.
    stored:
        The raw string from the content column (``section_data``,
        ``rich_text``, …) or ``None`` when empty.
    lang:
        Language code used to resolve the display labels.
    prompt:
        Optional replacement prompt text. Defaults to the standard editor
        prompt so every module reads the same instruction.

    Returns
    -------
    str
        Text safe to send with ``parse_mode="HTML"``.
    """
    title_html = html.escape(title or "", quote=True)
    if stored and stored.strip():
        display = t(
            Keys.EDITOR_SECTION_CURRENT,
            lang=lang,
            title=title_html,
            content=render_stored_content(stored),
        )
    else:
        display = t(Keys.EDITOR_SECTION_EMPTY, lang=lang, title=title_html)
    edit_prompt = prompt if prompt is not None else t(Keys.EDITOR_SECTION_PROMPT, lang=lang)
    return f"{display}\n\n{edit_prompt}"
