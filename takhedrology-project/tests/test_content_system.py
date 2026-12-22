"""Tests for the Global Content Formatting System (src.utils.content).

These prove that a SINGLE generic content pipeline handles rich text for every
content type: plain text, entities (bold/italic/underline/strikethrough/
code/pre/blockquote), nested/adjacent entities, Arabic, numbers, punctuation,
paragraphs, line breaks, whitespace, and HTML special characters.

Then a small number of integration tests prove Drugs (via TopicSection
storage) and Airway (via AirwayTopic.rich_text storage) both route through the
same global functions.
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

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_content_sys_")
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


from src.utils.content import capture_content, render_stored_content  # noqa: E402
from telegram import MessageEntity  # noqa: E402
from src.utils.entity_utils import encode_section_content  # noqa: E402


def _B(text, offset, length):
    return MessageEntity(type="bold", offset=offset, length=length)


def _I(text, offset, length):
    return MessageEntity(type="italic", offset=offset, length=length)


def _U(text, offset, length):
    return MessageEntity(type="underline", offset=offset, length=length)


def _S(text, offset, length):
    return MessageEntity(type="strikethrough", offset=offset, length=length)


# ══════════════════════════════════════════════════════════════════
# 1. The global formatter handles plain text and all entity types
# ══════════════════════════════════════════════════════════════════
def test_global_plain_text():
    assert render_stored_content("Just some text") == "Just some text"
    assert render_stored_content("") == ""
    assert render_stored_content(None) == ""
    print("  [GlobalContent] 1. plain text: PASS")


def test_global_all_entity_types():
    assert apply_plain("Bold text", [_B(None, 0, 4)]) == "<b>Bold</b> text"
    assert apply_plain("Ital text", [_I(None, 0, 4)]) == "<i>Ital</i> text"
    assert apply_plain("under", [_U(None, 0, 5)]) == "<u>under</u>"
    assert apply_plain("strike", [_S(None, 0, 6)]) == "<s>strike</s>"
    assert apply_plain("run(n=1)", [MessageEntity(type="code", offset=0, length=8)]) == "<code>run(n=1)</code>"
    assert apply_plain("a\nb", [MessageEntity(type="pre", offset=0, length=3)]) == "<pre>a\nb</pre>"
    assert apply_plain("quote", [MessageEntity(type="blockquote", offset=0, length=5)]) == "<blockquote>quote</blockquote>"
    print("  [GlobalContent] 2. bold/italic/underline/strike/code/pre/blockquote: PASS")


def apply_plain(text, entities):
    return render_stored_content(encode_section_content(text, entities))


# ══════════════════════════════════════════════════════════════════
# 2. Nested / adjacent entities
# ══════════════════════════════════════════════════════════════════
def test_global_nested_entities_text_faithful():
    rendered = apply_plain("0123456789", [_B(None, 0, 10), _I(None, 2, 3)])
    assert rendered == "<b>01</b><b><i>234</i></b><b>56789</b>"
    print("  [GlobalContent] 3. nested entities (text-faithful): PASS")


def test_global_adjacent_entities_space_preserved():
    rendered = apply_plain("AA BB", [_B(None, 0, 2), _I(None, 3, 2)])
    assert rendered == "<b>AA</b> <i>BB</i>"
    print("  [GlobalContent] 4. adjacent entities, space preserved: PASS")


# ══════════════════════════════════════════════════════════════════
# 3. Arabic, Arabic+English, numbers, punctuation
# ══════════════════════════════════════════════════════════════════
def test_global_arabic_bold():
    rendered = apply_plain("يتكوّن من الأنف", [_B(None, 0, 5)])
    assert rendered == "<b>يتكوّ</b>ن من الأنف"
    print("  [GlobalContent] 5. Arabic bold: PASS")


def test_global_arabic_english_mixed():
    rendered = apply_plain("A يتكوّن B", [_B(None, 2, 5)])
    assert rendered == "A <b>يتكوّ</b>ن B"
    print("  [GlobalContent] 6. Arabic+English mixed: PASS")


def test_global_numbers_punctuation():
    rendered = apply_plain("CN IX (Glossopharyngeal)", [_B(None, 0, 4)])
    assert rendered == "<b>CN I</b>X (Glossopharyngeal)"
    # punctuation preserved verbatim in plain text
    assert render_stored_content("5 < 6, 7 > 4, 8 & 9") == "5 &lt; 6, 7 &gt; 4, 8 &amp; 9"
    print("  [GlobalContent] 7. numbers + punctuation: PASS")


# ══════════════════════════════════════════════════════════════════
# 4. Paragraphs, intentional line breaks, whitespace
# ══════════════════════════════════════════════════════════════════
def test_global_paragraphs_linebreaks_whitespace_preserved():
    body = "Para 1\n\nPara 2\n   indented\nList item"
    assert render_stored_content(body) == body
    # UTF-16 emoji offsets handled
    rendered = apply_plain("😀AB", [MessageEntity(type="bold", offset=2, length=2)])
    assert rendered == "😀<b>AB</b>"
    print("  [GlobalContent] 8. paragraphs/line breaks/whitespace + emoji: PASS")


# ══════════════════════════════════════════════════════════════════
# 5. HTML special characters / escaping (no double-escape, no injection)
# ══════════════════════════════════════════════════════════════════
def test_global_html_escaping_no_injection():
    assert render_stored_content("Never <b>bold</b>") == "Never &lt;b&gt;bold&lt;/b&gt;"
    rendered = apply_plain("x<y", [_B(None, 0, 3)])
    assert rendered == "<b>x&lt;y</b>"
    assert "&amp;lt;" not in rendered
    print("  [GlobalContent] 9. HTML escaping, no double-escape, no injection: PASS")


# ══════════════════════════════════════════════════════════════════
# 6. Editing: capture/re-save/render stays stable
# ══════════════════════════════════════════════════════════════════
def test_global_edit_stability():
    raw = "  فرمت الدواء   "
    stored1 = capture_content(raw, raw.strip(), [_B(raw, 2, 5)])
    t1, _ = __import__("src.utils.entity_utils", fromlist=["decode_section_content"]).decode_section_content(stored1)
    # re-capture the same stripped text (simulating edit) produces identical storage
    stored2 = capture_content(t1, t1, [_B(t1, 0, 5)])
    assert stored1 == stored2 or decode_plain(stored1) == decode_plain(stored2)
    assert render_stored_content(stored1) == render_stored_content(stored2)
    print("  [GlobalContent] 10. edit stability: PASS")


def decode_plain(stored):
    text, _ = __import__("src.utils.entity_utils", fromlist=["decode_section_content"]).decode_section_content(stored)
    return text


# ══════════════════════════════════════════════════════════════════
# 7. capture_content: offset rebasing on leading whitespace
# ══════════════════════════════════════════════════════════════════
def test_global_capture_rebases_offsets():
    raw = "   Hello world"
    stored = capture_content(raw, "Hello world", [_B(raw, 3, 5)])
    text, ents = __import__("src.utils.entity_utils", fromlist=["decode_section_content"]).decode_section_content(stored)
    assert text == "Hello world"
    assert [(e.type, e.offset, e.length) for e in ents] == [("bold", 0, 5)]
    print("  [GlobalContent] 11. capture offsets rebased: PASS")


def test_global_capture_no_entities_plain():
    assert capture_content("  plain  ", "plain", []) == "plain"
    print("  [GlobalContent] 12. no entities -> plain string: PASS")


# ══════════════════════════════════════════════════════════════════
# Integration: Drugs and Airway route through the SAME global functions
# ══════════════════════════════════════════════════════════════════
async def test_drugs_uses_global_pipeline():
    # Drugs stores section content via encode_section_content / decode via the
    # shared system; verify the global reader renders a stored Drugs section.
    stored = "{\"text\": \"Use carefully\", \"entities\": [{\"type\": \"bold\", \"offset\": 4, \"length\": 4}]}"
    rendered = render_stored_content(stored)
    assert rendered == "Use <b>care</b>fully"
    print("  [GlobalContent] 13. Drugs section content via global renderer: PASS")


async def test_drugs_handler_capture_via_global():
    from src.handlers.editor import receive_content
    from src.states.editor import EditorState
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from sqlalchemy import select
    from src.models.module import Module
    from src.models.content_status import ContentStatus
    from src.models.user import User
    from src.models.topic import Topic

    async def create_drugs_topic():
        async with _test_session_factory() as session:
            mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one()
            status = (await session.execute(select(ContentStatus).where(ContentStatus.name == "draft"))).scalar_one()
            user = (await session.execute(select(User).where(User.telegram_id == 1330250174))).scalar_one_or_none()
            topic = Topic(
                module_id=mod.id, slug="global-drug-test", title="Global Drug",
                description="d", status_id=status.id, created_by=user.id if user else 1,
            )
            session.add(topic)
            await session.commit()
            return topic.id

    topic_id = await create_drugs_topic()

    message = SimpleNamespace(
        text="  **Bold** item  ",
        entities=[MessageEntity(type="bold", offset=2, length=8)],
        reply_text=AsyncMock(),
        chat=SimpleNamespace(id=1),
    )
    update = SimpleNamespace(message=message, effective_user=SimpleNamespace(id=999))
    context = SimpleNamespace(
        user_data={
            "editor_topic_id": topic_id,
            "editor_section_key": "mechanism",
            "editor_module_slug": "drugs",
        },
        bot=AsyncMock(),
    )
    result = await receive_content(update, context)

    from src.services.topic_editor_service import TopicEditorService
    async with _test_session_factory() as session:
        svc = TopicEditorService(session)
        stored = await svc.get_section_content(topic_id, "mechanism")

    text, ents = __import__("src.utils.entity_utils", fromlist=["decode_section_content"]).decode_section_content(stored)
    assert text == "**Bold** item"
    assert render_stored_content(stored) == "<b>**Bold**</b> item"
    print("  [GlobalContent] 14. Drugs editor (receive_content) captures via global: PASS")


async def test_airway_uses_global_pipeline():
    from sqlalchemy import select

    from src.models.module import Module
    from src.services.content_tree_service import ContentTreeService

    async with _test_session_factory() as session:
        module_id = (
            await session.execute(select(Module.id).where(Module.slug == "airway"))
        ).scalar_one()
        svc = ContentTreeService(session)
        sec = await svc.create_section(module_id, name="Global Airway Section")
        topic = await svc.create_topic(
            module_id, parent_id=sec.id, title="Airway Global", is_published=True,
            rich_text="{\"text\": \"Anatomy\", \"entities\": [{\"type\": \"bold\", \"offset\": 0, \"length\": 7}]}",
        )
        loaded = await svc.get_topic(topic.id)

    assert render_stored_content(loaded.rich_text) == "<b>Anatomy</b>"
    # capture_content is the same global function used by the airway editor
    raw = "  تشريح عام  "
    stored = capture_content(raw, "تشريح عام", [MessageEntity(type="bold", offset=2, length=5)])
    assert render_stored_content(stored) == "<b>تشريح</b> عام"
    print("  [GlobalContent] 15. Airway uses global capture + render: PASS")


# ══════════════════════════════════════════════════════════════════
# 16. Shared edit prompt — the single global content-editing path
# ══════════════════════════════════════════════════════════════════
def test_shared_edit_prompt_matches_drugs_editor_output():
    # The Drugs editor output must be byte-identical through the shared
    # builder (no Drugs regression).
    from src.handlers.content_editing import build_content_edit_prompt
    from src.i18n import Keys, t

    stored = (
        "{\"text\": \"Use carefully\", "
        "\"entities\": [{\"type\": \"bold\", \"offset\": 4, \"length\": 4}]}"
    )
    title = "💊 Dosage"
    lang = "en"
    content = render_stored_content(stored)
    display = t(Keys.EDITOR_SECTION_CURRENT, lang=lang, title=title, content=content)
    expected = f"{display}\n\n{t(Keys.EDITOR_SECTION_PROMPT, lang=lang)}"
    assert build_content_edit_prompt(title=title, stored=stored, lang=lang) == expected

    display_empty = t(Keys.EDITOR_SECTION_EMPTY, lang=lang, title=title)
    expected_empty = f"{display_empty}\n\n{t(Keys.EDITOR_SECTION_PROMPT, lang=lang)}"
    assert build_content_edit_prompt(title=title, stored=None, lang=lang) == expected_empty
    print("  [GlobalContent] 16. Shared edit prompt equals Drugs editor output: PASS")


def test_shared_edit_prompt_reusable_for_future_module():
    # A future module supplies only title + stored content + lang — no
    # module-specific formatter/editor is required to inherit the workflow.
    from src.handlers.content_editing import build_content_edit_prompt

    stored = encode_section_content("Equip", [MessageEntity(type="bold", offset=0, length=5)])
    text = build_content_edit_prompt(title="Future Topic", stored=stored, lang="ar")
    assert "<b>Equip</b>" in text
    assert "أرسل المحتوى الجديد" in text, f"standard editor prompt (ar) expected, got {text!r}"

    empty = build_content_edit_prompt(title="Future Empty", stored="", lang="en")
    assert "Future Empty" in empty
    assert "No content yet" in empty
    assert "Send the new content" in empty
    print("  [GlobalContent] 17. Shared edit prompt reusable (future module): PASS")


async def test_drugs_section_selected_shows_current_content():
    # Handler-level regression: the Drugs editor still shows the existing
    # content and returns to AWAIT_CONTENT via the shared prompt builder.
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from sqlalchemy import select

    from src.handlers.editor import section_selected
    from src.models.content_status import ContentStatus
    from src.models.module import Module
    from src.models.topic import Topic
    from src.models.user import User
    from src.states.editor import EditorState

    async def create_drugs_topic():
        async with _test_session_factory() as session:
            mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one()
            status = (await session.execute(select(ContentStatus).where(ContentStatus.name == "draft"))).scalar_one()
            user = (await session.execute(select(User).where(User.telegram_id == 1330250174))).scalar_one_or_none()
            topic = Topic(
                module_id=mod.id, slug="sel-sec-test", title="Select Section Topic",
                description="d", status_id=status.id, created_by=user.id if user else 1,
            )
            session.add(topic)
            await session.commit()
            return topic.id

    topic_id = await create_drugs_topic()

    from src.services.topic_editor_service import TopicEditorService
    async with _test_session_factory() as session:
        svc = TopicEditorService(session)
        await svc.save_section(
            topic_id, "mechanism",
            capture_content("  **Old** body  ", "**Old** body",
                            [MessageEntity(type="bold", offset=2, length=7)]),
        )

    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=1),
        data=f"editor.sec:{topic_id}:mechanism",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    context = SimpleNamespace(
        bot=AsyncMock(),
        user_data={"language_code": "en", "editor_module_slug": "drugs"},
    )
    result = await section_selected(SimpleNamespace(callback_query=query), context)

    assert result == EditorState.AWAIT_CONTENT
    kwargs = query.edit_message_text.await_args.kwargs
    assert kwargs.get("parse_mode") == "HTML"
    text = kwargs["text"]
    assert "<b>**Old**</b> body" in text, f"existing Drugs content must render, got {text!r}"
    assert "Send the new content" in text, f"standard editor prompt expected, got {text!r}"
    print("  [GlobalContent] 18. Drugs section_selected shows current content (shared): PASS")


async def main():
    print("\n=== Global Content System Tests ===\n")
    fmts = [
        test_global_plain_text,
        test_global_all_entity_types,
        test_global_nested_entities_text_faithful,
        test_global_adjacent_entities_space_preserved,
        test_global_arabic_bold,
        test_global_arabic_english_mixed,
        test_global_numbers_punctuation,
        test_global_paragraphs_linebreaks_whitespace_preserved,
        test_global_html_escaping_no_injection,
        test_global_edit_stability,
        test_global_capture_rebases_offsets,
        test_global_capture_no_entities_plain,
    ]
    for f in fmts:
        f()
    await test_drugs_uses_global_pipeline()
    await test_drugs_handler_capture_via_global()
    await test_airway_uses_global_pipeline()
    print("\n=== All Global Content System tests passed ===")


if __name__ == "__main__":
    asyncio.run(main())
