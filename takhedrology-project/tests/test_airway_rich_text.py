"""Comprehensive regression tests for the Airway CMS Rich Text / HTML pipeline.

Covers the full lifecycle used by Airway topic content:

    admin Telegram text+entities
      -> shift_entities_for_stripped
      -> encode_section_content
      -> database
      -> decode_section_content
      -> apply_entities_to_html
      -> HTML escaping
      -> final message text

Asserts EXACT output (not merely that a message was sent), and covers:
whitespace, line breaks, entity types, nested/adjacent formatting, HTML
escaping, Arabic/Unicode/UTF-16 offsets, editing stability, backward
compatibility with plain text, and edge cases.
"""

import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

os.environ["TAKHEDROLOGY_TESTING"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_airway_rich_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test.db")

_test_engine = create_async_engine(
    f"sqlite+aiosqlite:///{_TEST_DB_PATH}", echo=False, future=True, poolclass=NullPool,
)
_test_session_factory = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)

import src.core.database.engine as _engine_mod  # noqa: E402
from src.core.database.base import Base  # noqa: E402
import src.models  # noqa: F401, E402
from src.core.database.seed import seed_all  # noqa: E402
from src.i18n import get_service  # noqa: E402

get_service()


@pytest.fixture(scope="module", autouse=True)
def _pytest_session_db():
    async def _setup():
        async with _test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with _test_session_factory() as session:
            await seed_all(session)
            from src.services.user_service import UserService
            await UserService(session).get_or_create_user(
                telegram_id=1330250174, username="testadmin", first_name="Admin", last_name="Test"
            )

    original_engine = _engine_mod.engine
    original_factory = _engine_mod.async_session_factory
    _engine_mod.engine = _test_engine
    _engine_mod.async_session_factory = _test_session_factory
    try:
        asyncio.run(_setup())
        yield
    finally:
        asyncio.run(_test_engine.dispose())
        _engine_mod.engine = original_engine
        _engine_mod.async_session_factory = original_factory
        shutil.rmtree(_TEST_DB_DIR, ignore_errors=True)


from src.utils.text_formatter import TextFormatter  # noqa: E402
from src.utils.entity_utils import (  # noqa: E402
    apply_entities_to_html,
    decode_section_content,
    encode_section_content,
    shift_entities_for_stripped,
)
from telegram import MessageEntity  # noqa: E402

_REMOVE_TAGS = ["b", "i", "u", "s", "code", "pre", "blockquote"]


def _rendered_body(body: str) -> str:
    """Mirror tree_topic_view_callback body rendering exactly."""
    raw_text, ents = decode_section_content(body)
    if ents:
        return apply_entities_to_html(raw_text, ents)
    return TextFormatter.escape(raw_text)


def _capture(raw_text: str, entities) -> str:
    """Mirror tree_pending_message capture exactly (strip + shift + encode)."""
    stripped = (raw_text or "").strip()
    ents = shift_entities_for_stripped(raw_text, stripped, entities or [])
    return encode_section_content(stripped, ents)


async def _airway_module_id() -> int:
    from sqlalchemy import select
    from src.models.module import Module
    async with _test_session_factory() as session:
        return (await session.execute(select(Module).where(Module.slug == "airway"))).scalar_one().id


async def _new_topic() -> int:
    from src.services.content_tree_service import ContentTreeService
    module_id = await _airway_module_id()
    async with _test_session_factory() as session:
        service = ContentTreeService(session)
        sec = await service.create_section(module_id, name="RT Section")
        topic = await service.create_topic(module_id, parent_id=sec.id, title="RT Topic", is_published=True)
        return topic.id, sec.id


async def _render_title_view(topic_id: int):
    from src.handlers.content_tree import tree_topic_view_callback
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    query = SimpleNamespace(
        message=message, from_user=SimpleNamespace(id=1),
        data=f"tree.topic.view:{topic_id}", answer=AsyncMock(), edit_message_text=AsyncMock(),
    )
    context = SimpleNamespace(bot=AsyncMock(), user_data={"language_code": "en"})
    await tree_topic_view_callback(SimpleNamespace(callback_query=query), context)
    return query.edit_message_text.await_args.kwargs["text"]


# ══════════════════════════════════════════════════════════════════
# 1. Backward compatibility — plain text topics (no entities)
# ══════════════════════════════════════════════════════════════════
def test_plain_text_roundtrip_preserved():
    # Plain text (no entities) is stored verbatim and echoed back with no tags.
    assert encode_section_content("Just text", []) == "Just text"
    assert _rendered_body("Just text") == "Just text"
    # Existing DB representation (plain string) decodes as plain text, no entities.
    text, ents = decode_section_content("Just text")
    assert text == "Just text" and ents == []
    print("  [Airway RT] 1. plain-text backward compatible: PASS")


# ══════════════════════════════════════════════════════════════════
# 2. Whitespace / line-break preservation (intentional formatting kept)
# ══════════════════════════════════════════════════════════════════
def test_intentional_blank_lines_and_indent_preserved():
    body = "P1\n\nP2\n   indented\n• list item"
    rendered = _rendered_body(body)
    # No entities => TextFormatter.escape, whitespace preserved verbatim.
    assert rendered == body, "intentional blank lines / indentation must be preserved"
    print("  [Airway RT] 2a. blank lines + indentation preserved: PASS")


def test_internal_spaces_preserved():
    body = "a   b   c"
    assert _rendered_body(body) == "a   b   c"
    print("  [Airway RT] 2b. internal spaces preserved: PASS")


def test_capture_strips_only_outer_whitespace():
    captured = _capture("  \nLine1\nLine2\n  ", [])
    assert captured == "Line1\nLine2", "outer whitespace stripped, interior preserved"
    # interior blank lines survive capture
    captured2 = _capture("  A\n\nB  ", [])
    assert captured2 == "A\n\nB"
    print("  [Airway RT] 2c. capture strips only outer whitespace: PASS")


def test_full_linebreak_roundtrip():
    body = "First line.\n\nSecond line.\n\n\nThird line."
    # Plain text: renderer must not collapse or duplicate the newlines.
    assert _rendered_body(body) == body
    print("  [Airway RT] 2d. exact newline round-trip: PASS")


# ══════════════════════════════════════════════════════════════════
# 3. Entities — exact rendering
# ══════════════════════════════════════════════════════════════════
def test_bold_entity_exact():
    rendered = apply_entities_to_html("Hello WORLD", [MessageEntity(type="bold", offset=0, length=5)])
    assert rendered == "<b>Hello</b> WORLD"
    print("  [Airway RT] 3a. bold exact: PASS")


def test_italic_underline_strikethrough():
    assert apply_entities_to_html(
        "abc def", [MessageEntity(type="italic", offset=0, length=3)]
    ) == "<i>abc</i> def"
    assert apply_entities_to_html(
        "abc def", [MessageEntity(type="underline", offset=4, length=3)]
    ) == "abc <u>def</u>"
    assert apply_entities_to_html(
        "abc def", [MessageEntity(type="strikethrough", offset=0, length=3)]
    ) == "<s>abc</s> def"
    print("  [Airway RT] 3b. italic/underline/strikethrough: PASS")


def test_code_and_pre():
    assert apply_entities_to_html(
        "run(n=1)", [MessageEntity(type="code", offset=0, length=8)]
    ) == "<code>run(n=1)</code>"
    assert apply_entities_to_html(
        "a\nb", [MessageEntity(type="pre", offset=0, length=3)]
    ) == "<pre>a\nb</pre>"
    print("  [Airway RT] 3c. code + pre: PASS")


def test_blockquote():
    assert apply_entities_to_html(
        "تشريح", [MessageEntity(type="blockquote", offset=0, length=5)]
    ) == "<blockquote>تشريح</blockquote>"
    print("  [Airway RT] 3d. blockquote: PASS")


def test_adjacent_entities():
    rendered = apply_entities_to_html(
        "AA BB",
        [MessageEntity(type="bold", offset=0, length=2), MessageEntity(type="italic", offset=3, length=2)],
    )
    assert rendered == "<b>AA</b> <i>BB</i>"
    print("  [Airway RT] 3e. adjacent entities, space preserved between: PASS")


def test_nested_entities():
    # Entities with different ranges are rendered segment-by-segment; each segment
    # is escaped once and the underlying text is preserved exactly once.
    rendered = apply_entities_to_html(
        "0123456789",
        [MessageEntity(type="bold", offset=0, length=10), MessageEntity(type="italic", offset=2, length=3)],
    )
    assert rendered == "<b>01</b><b><i>234</i></b><b>56789</b>"
    # Text is preserved exactly once; both tags present.
    assert "".join(rendered.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "")) == "0123456789"
    print("  [Airway RT] 3f. nested entities (text-faithful): PASS")


def test_same_range_entities():
    rendered = apply_entities_to_html(
        "Hello",
        [MessageEntity(type="bold", offset=0, length=5), MessageEntity(type="italic", offset=0, length=5)],
    )
    assert rendered == "<b><i>Hello</i></b>"
    print("  [Airway RT] 3g. same-range nested entities: PASS")


# ══════════════════════════════════════════════════════════════════
# 4. HTML escaping
# ══════════════════════════════════════════════════════════════════
def test_html_special_chars_escaped_no_double_escape():
    # No entities: TextFormatter.escape escapes < > & (but NOT <b> injection).
    assert _rendered_body("Never <b>bold</b>") == "Never &lt;b&gt;bold&lt;/b&gt;"
    # With an entity, the inner segment is escaped once.
    rendered = apply_entities_to_html(
        "x<y", [MessageEntity(type="bold", offset=0, length=3)]
    )
    assert rendered == "<b>x&lt;y</b>"
    # No double escaping: the escaped form does not itself get escaped twice.
    assert "&amp;lt;" not in rendered
    print("  [Airway RT] 4a. HTML escaping, no double escape: PASS")


def test_literal_html_is_not_interpreted():
    body = _rendered_body("5 < 6 and 7 > 4 & 2")
    assert body == "5 &lt; 6 and 7 &gt; 4 &amp; 2"
    print("  [Airway RT] 4b. literal HTML chars not interpreted: PASS")


async def test_title_escaped_in_viewer():
    # A topic title containing HTML must be escaped (never injected as a tag).
    from src.services.content_tree_service import ContentTreeService
    module_id = await _airway_module_id()
    async with _test_session_factory() as session:
        service = ContentTreeService(session)
        sec = await service.create_section(module_id, name="S")
        topic = await service.create_topic(
            module_id, parent_id=sec.id, title="Airway <b>History</b>",
            is_published=True, rich_text="Body",
        )

    text = await _render_title_view(topic.id)
    assert "<b>Airway &lt;b&gt;History&lt;/b&gt;</b>" in text
    assert "<b>Airway <b>History</b></b>" not in text
    print("  [Airway RT] 4c. title HTML-escaped in viewer: PASS")


# ══════════════════════════════════════════════════════════════════
# 5. Arabic / Unicode / UTF-16
# ══════════════════════════════════════════════════════════════════
def test_arabic_bold_exact():
    rendered = apply_entities_to_html(
        "يتكوّن من الأنف", [MessageEntity(type="bold", offset=0, length=5)]
    )
    assert rendered == "<b>يتكوّ</b>ن من الأنف"
    print("  [Airway RT] 5a. Arabic bold exact: PASS")


def test_arabic_english_mixed():
    rendered = apply_entities_to_html(
        "A يتكوّن B",
        [MessageEntity(type="bold", offset=2, length=5)],
    )
    assert rendered == "A <b>يتكوّ</b>ن B"
    print("  [Airway RT] 5b. Arabic+English mixed bold: PASS")


def test_utf16_emoji_offset():
    # "😀" is 2 UTF-16 units; the next char is at str index 1 / utf16 offset 2.
    rendered = apply_entities_to_html(
        "😀AB", [MessageEntity(type="bold", offset=2, length=2)]
    )
    assert rendered == "😀<b>AB</b>", "offsets are UTF-16, must skip the emoji's 2 units"
    print("  [Airway RT] 5c. UTF-16 emoji offset: PASS")


def test_emoji_inside_entity():
    rendered = apply_entities_to_html(
        "A😀B", [MessageEntity(type="bold", offset=0, length=3)]
    )
    # utf16 length 3 = 'A' + emoji
    assert rendered == "<b>A😀</b>B"
    print("  [Airway RT] 5d. emoji inside bold (utf16 length): PASS")


def test_numbers_and_abbreviations():
    rendered = apply_entities_to_html(
        "CN IX (Glossopharyngeal)",
        [MessageEntity(type="bold", offset=0, length=4)],
    )
    assert rendered == "<b>CN I</b>X (Glossopharyngeal)"
    print("  [Airway RT] 5e. numbers/abbreviation offsets: PASS")


# ══════════════════════════════════════════════════════════════════
# 6. Capture offset shifting (editor input -> stored)
# ══════════════════════════════════════════════════════════════════
def test_shift_leading_whitespace_rebases_offsets():
    captured = _capture(
        "   Hello world",
        [MessageEntity(type="bold", offset=3, length=5)],
    )
    text, ents = decode_section_content(captured)
    assert text == "Hello world"
    assert [(e.type, e.offset, e.length) for e in ents] == [("bold", 0, 5)]
    assert apply_entities_to_html(text, ents) == "<b>Hello</b> world"
    print("  [Airway RT] 6a. leading-whitespace offset rebase: PASS")


def test_shift_leading_newlines():
    captured = _capture(
        "\n\nLine A\n\nLine B",
        [MessageEntity(type="bold", offset=2, length=6), MessageEntity(type="italic", offset=11, length=6)],
    )
    text, ents = decode_section_content(captured)
    assert text == "Line A\n\nLine B"
    assert [(e.type, e.offset, e.length) for e in ents] == [("bold", 0, 6), ("italic", 9, 5)]
    assert apply_entities_to_html(text, ents) == "<b>Line A</b>\n\nL<i>ine B</i>"
    print("  [Airway RT] 6b. leading newlines shifted: PASS")


def test_shift_trailing_whitespace_only():
    captured = _capture(
        "Bold   ",
        [MessageEntity(type="bold", offset=0, length=4)],
    )
    text, ents = decode_section_content(captured)
    assert text == "Bold"
    assert apply_entities_to_html(text, ents) == "<b>Bold</b>"
    print("  [Airway RT] 6c. trailing whitespace stripped, entity kept: PASS")


def test_no_entities_stored_plain():
    captured = _capture("plain content", [])
    assert captured == "plain content"
    print("  [Airway RT] 6d. no entities -> plain string stored: PASS")


# ══════════════════════════════════════════════════════════════════
# 7. Editing stability — formatted -> edit -> render stays stable
# ══════════════════════════════════════════════════════════════════
def test_edit_formatted_to_formatted_stable():
    body = "سرعة <b>إدارة</b> الدواء مهمة"
    # Round-trip the rendered body through decode+re-render; must be byte-stable.
    text, ents = decode_section_content(encode_section_content("سرعة إدارة الدواء مهمة", [MessageEntity(type="bold", offset=5, length=5)]))
    rendered1 = apply_entities_to_html(text, ents)
    # Re-encode (simulates saving again) and re-render
    re = encode_section_content(text, ents)
    t2, e2 = decode_section_content(re)
    rendered2 = apply_entities_to_html(t2, e2)
    assert rendered1 == rendered2, "rendering must be stable across re-encode"
    print("  [Airway RT] 7a. formatted->edit->render stable: PASS")


def test_edit_formatted_to_plain():
    # Replacing formatted content with plain text removes formatting, keeps text.
    plain = _capture("now plain", [])
    assert decode_section_content(plain) == ("now plain", [])
    print("  [Airway RT] 7b. formatted -> plain text: PASS")


# ══════════════════════════════════════════════════════════════════
# 8. Edge cases
# ══════════════════════════════════════════════════════════════════
def test_empty_and_whitespace_only():
    assert _rendered_body("") == ""
    assert encode_section_content("", []) == ""
    captured = _capture("   \n  ", [])
    assert captured == ""
    print("  [Airway RT] 8a. empty / whitespace-only handled: PASS")


def test_content_ending_with_newline_in_entity():
    # A trailing newline inside the stored body must not create a stray blank line
    # in the *rendered display* (the handler still joins title + body).
    body = "Ends with newline\n"
    rendered = _rendered_body(body)
    assert rendered == "Ends with newline\n"
    # The realistic path strips outer whitespace at capture, so a trailing newline
    # typed by an admin is removed before storage.
    assert _capture("Ends with newline\n", []) == "Ends with newline"
    print("  [Airway RT] 8b. trailing newline handled: PASS")


def test_long_content_no_truncation():
    long = "\n".join(f"Line {i} with Arabic نص عربي" for i in range(30))
    assert _rendered_body(long) == long
    print("  [Airway RT] 8c. long content not truncated/altered: PASS")


def test_unsupported_entity_type_pass_through_text():
    # text_link / spoiler are not rendered as tags, but the text is preserved.
    rendered = apply_entities_to_html(
        "see https://x.co", [MessageEntity(type="text_link", offset=4, length=15)]
    )
    assert rendered == "see https://x.co"
    print("  [Airway RT] 8d. unsupported entity: text preserved: PASS")


# ══════════════════════════════════════════════════════════════════
# 9. Handler-level capture of Telegram message with entities
# ══════════════════════════════════════════════════════════════════
async def test_handler_capture_encodes_entities():
    from src.handlers.content_tree import tree_pending_message
    from src.states.tree import TreePending
    from src.repositories.content_node_repository import ContentNodeRepository
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    topic_id, _ = await _new_topic()

    message = SimpleNamespace(
        text="  **Bold** item  ",
        entities=[MessageEntity(type="bold", offset=2, length=8)],
        reply_text=AsyncMock(),
        chat=SimpleNamespace(id=100),
    )
    update = SimpleNamespace(message=message, effective_user=SimpleNamespace(id=999))
    context = SimpleNamespace(
        user_data={"tree_pending": TreePending.ADD_TOPIC_RICH_TEXT, "tree_draft_id": topic_id},
        bot=AsyncMock(),
    )
    await tree_pending_message(update, context)

    async with _test_session_factory() as session:
        pages = await ContentNodeRepository(session).get_pages(topic_id)
        assert pages, "first content must land in a Topic page"
        stored = pages[0].rich_text

    text, ents = decode_section_content(stored)
    assert text == "**Bold** item", stored
    assert [(e.type, e.offset, e.length) for e in ents] == [("bold", 0, 8)], ents
    assert apply_entities_to_html(text, ents) == "<b>**Bold**</b> item"
    print("  [Airway RT] 9. handler capture encodes entities + shifts: PASS")


async def main():
    print("\n=== Airway Rich Text Regression Tests ===\n")
    test_plain_text_roundtrip_preserved()
    test_intentional_blank_lines_and_indent_preserved()
    test_internal_spaces_preserved()
    test_capture_strips_only_outer_whitespace()
    test_full_linebreak_roundtrip()
    test_bold_entity_exact()
    test_italic_underline_strikethrough()
    test_code_and_pre()
    test_blockquote()
    test_adjacent_entities()
    test_nested_entities()
    test_same_range_entities()
    test_html_special_chars_escaped_no_double_escape()
    test_literal_html_is_not_interpreted()
    await test_title_escaped_in_viewer()
    test_arabic_bold_exact()
    test_arabic_english_mixed()
    test_utf16_emoji_offset()
    test_emoji_inside_entity()
    test_numbers_and_abbreviations()
    test_shift_leading_whitespace_rebases_offsets()
    test_shift_leading_newlines()
    test_shift_trailing_whitespace_only()
    test_no_entities_stored_plain()
    test_edit_formatted_to_formatted_stable()
    test_edit_formatted_to_plain()
    test_empty_and_whitespace_only()
    test_content_ending_with_newline_in_entity()
    test_long_content_no_truncation()
    test_unsupported_entity_type_pass_through_text()
    await test_handler_capture_encodes_entities()
    print("\n=== All Airway Rich Text tests passed ===")


if __name__ == "__main__":
    asyncio.run(main())
