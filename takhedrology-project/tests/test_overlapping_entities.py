"""Tests for overlapping Telegram entities - ensuring text is never duplicated.

These tests verify that apply_entities_to_html correctly handles overlapping
and nested entities without duplicating the underlying source text.

Fundamental invariant: THE UNDERLYING SOURCE TEXT MUST BE EMITTED EXACTLY ONCE.
"""

import re
import json
import pytest
from telegram import MessageEntity

from src.utils.entity_utils import (
    apply_entities_to_html,
    encode_section_content,
    decode_section_content,
    shift_entities_for_stripped,
)


def get_base_text(rendered: str) -> str:
    """Strip all HTML tags to get the base text."""
    return re.sub(r"<[^>]+>", "", rendered)


class TestOverlappingEntities:
    """Tests for overlapping and nested MessageEntity handling."""

    def test_bold_and_underline_same_range(self):
        """A) Bold + underline over exactly the same range."""
        text = "Atropine"
        entities = [
            MessageEntity(type="bold", offset=0, length=8),
            MessageEntity(type="underline", offset=0, length=8),
        ]
        rendered = apply_entities_to_html(text, entities)
        # The underlying source text must appear exactly once
        assert rendered.count("Atropine") == 1
        assert get_base_text(rendered) == text
        # Both tags should be present (nested)
        assert "<b>" in rendered and "<u>" in rendered

    def test_bold_underline_italic_same_range(self):
        """B) bold + underline + italic over exactly the same range."""
        text = "Atropine"
        entities = [
            MessageEntity(type="bold", offset=0, length=8),
            MessageEntity(type="underline", offset=0, length=8),
            MessageEntity(type="italic", offset=0, length=8),
        ]
        rendered = apply_entities_to_html(text, entities)
        assert rendered.count("Atropine") == 1
        assert get_base_text(rendered) == text
        assert "<b>" in rendered and "<u>" in rendered and "<i>" in rendered

    def test_bold_outer_underline_inner(self):
        """C) bold outer range + underline inner range."""
        text = "Atropine"
        entities = [
            MessageEntity(type="bold", offset=0, length=8),
            MessageEntity(type="underline", offset=2, length=3),  # "rop"
        ]
        rendered = apply_entities_to_html(text, entities)
        # Underlying text once (may be split into tagged segments)
        assert get_base_text(rendered) == text
        # "rop" must appear exactly once, wrapped in both tags
        assert rendered.count("rop") == 1
        assert "<u>rop</u>" in rendered

    def test_arabic_with_overlapping_entities(self):
        """D) Arabic text with overlapping formatting."""
        text = "البروبوفول"
        entities = [
            MessageEntity(type="bold", offset=0, length=10),
            MessageEntity(type="underline", offset=0, length=10),
        ]
        rendered = apply_entities_to_html(text, entities)
        assert rendered.count(text) == 1
        assert get_base_text(rendered) == text
        assert "<b>" in rendered and "<u>" in rendered

    def test_mixed_arabic_english_overlapping(self):
        """E) mixed Arabic/English text with overlapping formatting."""
        text = "Atropine - مخدر"
        entities = [
            MessageEntity(type="bold", offset=0, length=8),
            MessageEntity(type="underline", offset=0, length=8),
        ]
        rendered = apply_entities_to_html(text, entities)
        assert rendered.count("Atropine") == 1
        assert get_base_text(rendered) == text

    def test_non_overlapping_entities(self):
        """Non-overlapping entities should be independent."""
        text = "Atropine"
        entities = [
            MessageEntity(type="bold", offset=0, length=3),
            MessageEntity(type="underline", offset=5, length=3),
        ]
        rendered = apply_entities_to_html(text, entities)
        assert get_base_text(rendered) == text

    def test_partially_overlapping_entities(self):
        """Partially overlapping entities should handle boundaries correctly."""
        text = "Atropine"
        entities = [
            MessageEntity(type="bold", offset=0, length=5),
            MessageEntity(type="underline", offset=3, length=5),
        ]
        rendered = apply_entities_to_html(text, entities)
        assert get_base_text(rendered) == text

    def test_entity_with_newlines(self):
        """Entity spanning text with newlines."""
        text = "Line1\nLine2\nLine3"
        entities = [
            MessageEntity(type="bold", offset=0, length=17),
        ]
        rendered = apply_entities_to_html(text, entities)
        assert rendered.count(text) == 1

    def test_unsupported_entity_overlapping_supported(self):
        """Unsupported entity should not duplicate when also covering supported ones."""
        text = "Atropine"
        entities = [
            MessageEntity(type="bold", offset=0, length=8),
            MessageEntity(type="spoiler", offset=0, length=8),  # Unsupported
        ]
        rendered = apply_entities_to_html(text, entities)
        assert rendered.count("Atropine") == 1
        assert get_base_text(rendered) == text

    def test_multiple_same_style_overlapping(self):
        """Multiple bold entities on overlapping ranges."""
        text = "Atropine"
        entities = [
            MessageEntity(type="bold", offset=0, length=8),
            MessageEntity(type="bold", offset=2, length=4),
        ]
        rendered = apply_entities_to_html(text, entities)
        assert get_base_text(rendered) == text

    def test_deeply_nested_entities(self):
        """Deeply nested entities (4+ levels)."""
        text = "Atropine"
        entities = [
            MessageEntity(type="bold", offset=0, length=8),
            MessageEntity(type="underline", offset=0, length=8),
            MessageEntity(type="italic", offset=0, length=8),
            MessageEntity(type="strikethrough", offset=0, length=8),
        ]
        rendered = apply_entities_to_html(text, entities)
        assert rendered.count("Atropine") == 1
        assert get_base_text(rendered) == text
        assert "<b>" in rendered and "<u>" in rendered
        assert "<i>" in rendered and "<s>" in rendered

    def test_strip_offsets_preserved(self):
        """Entity offsets survive text.strip() in the live save path."""
        full = "  Atropine"  # user pasted content with leading whitespace
        entities = [
            MessageEntity(type="bold", offset=2, length=8),
            MessageEntity(type="underline", offset=2, length=8),
        ]
        stripped = full.strip()
        shifted = shift_entities_for_stripped(full, stripped, entities)
        assert [e.offset for e in shifted] == [0, 0]
        rendered = apply_entities_to_html(stripped, shifted)
        assert rendered.count("Atropine") == 1
        assert "<b>" in rendered and "<u>" in rendered

    def test_strip_offsets_trailing(self):
        """Trailing whitespace strip must clamp entity lengths, not drop them."""
        full = "Atropine  "  # trailing whitespace removed by strip
        entities = [
            MessageEntity(type="bold", offset=0, length=8),
        ]
        stripped = full.strip()
        shifted = shift_entities_for_stripped(full, stripped, entities)
        assert shifted
        assert shifted[0].length == 8
        rendered = apply_entities_to_html(stripped, shifted)
        assert rendered.count("Atropine") == 1
        assert "<b>" in rendered

    def test_round_trip_overlapping_entities(self):
        """Full encode -> decode -> render cycle for the exact bug."""
        text = "Atropine"
        entities = [
            MessageEntity(type="bold", offset=0, length=8),
            MessageEntity(type="underline", offset=0, length=8),
        ]
        stored = encode_section_content(text, entities)
        data = json.loads(stored)
        assert data["text"] == text
        decoded_text, decoded_entities = decode_section_content(stored)
        rendered = apply_entities_to_html(decoded_text, decoded_entities)
        assert rendered.count("Atropine") == 1
        assert "<b>" in rendered and "<u>" in rendered
