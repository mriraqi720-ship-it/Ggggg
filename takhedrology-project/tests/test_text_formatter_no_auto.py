'''Tests ensuring TextFormatter no longer applies automatic formatting.

The TextFormatter.format_section() should only HTML‑escape the input text and
preserve the original content. No markdown, headings, list detection, or other
transformations should occur.
'''

import html
import pytest

from src.utils.text_formatter import TextFormatter


def test_format_section_escapes_html():
    raw = "Some <b>bold</b> & special \"chars\""
    escaped = html.escape(raw, quote=True)
    assert TextFormatter.format_section(raw) == escaped


def test_format_section_no_auto_bold():
    # Input contains explicit markdown bold markup – it should NOT be converted to <b>
    txt = "**bold** text"
    # The only transformation is HTML escaping, which leaves asterisks unchanged.
    assert "<b>" not in TextFormatter.format_section(txt)


def test_format_section_no_heading():
    txt = "# Heading"
    assert "<b>" not in TextFormatter.format_section(txt)


def test_format_section_no_list():
    txt = "1. Item"
    # Should remain exactly as input (escaped)
    assert "<b>1.</b>" not in TextFormatter.format_section(txt)
    assert TextFormatter.format_section(txt).strip() == html.escape(txt, quote=True)
