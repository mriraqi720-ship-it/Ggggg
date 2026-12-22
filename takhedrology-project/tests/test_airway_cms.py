"""Tests for the database-driven Content Tree CMS (Airway module).

Verifies the full Airway feature set:
 1. Section creation (normalized name), and section listing/ordering.
 2. Topic creation within a section.
 3. Section → topic relationship.
 4. Draft (unpublished) topics hidden from normal users.
 5. Published + enabled topics visible to normal users.
 6. References stored separately per topic (content_node_reference) and formatted.
 7. Media ordering when linking media to a topic.
 8. Editing a topic (title + rich text).
 9. Enable/disable semantics for sections and topics vs user visibility.
10. Deletion (topic delete + section cascade).
11. Reordering (swap tree_node sections/topics).
12. Back-navigation state (user_data remembers the active section).
13. Admin-access gating on the admin panel.

Tests run on an in-memory/SQLite engine with ``Base.metadata.create_all`` so
all registered models (including the content tree tables) are auto-created.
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

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_airway_cms_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test.db")

_test_engine = create_async_engine(
    f"sqlite+aiosqlite:///{_TEST_DB_PATH}",
    echo=False,
    future=True,
    poolclass=NullPool,
)
_test_session_factory = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)

import src.core.database.engine as _engine_mod  # noqa: E402

from src.core.database.base import Base  # noqa: E402
import src.models  # noqa: F401, E402  (registers all models)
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
            svc = UserService(session)
            await svc.get_or_create_user(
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


async def _airway_module_id() -> int:
    from sqlalchemy import select

    from src.models.module import Module

    async with _test_session_factory() as session:
        return (
            await session.execute(select(Module).where(Module.slug == "airway"))
        ).scalar_one().id


def _svc():
    from src.core.database.engine import async_session_factory
    from src.services.content_tree_service import ContentTreeService

    return ContentTreeService(async_session_factory())


class _SessionCtx:
    """Async context manager wrapping a session factory for ContentTreeService."""

    def __init__(self):
        from src.core.database.engine import async_session_factory

        self._factory = async_session_factory

    async def __aenter__(self):
        self.session = await self._factory().__aenter__()
        from src.services.content_tree_service import ContentTreeService

        self.service = ContentTreeService(self.session)
        return self.service

    async def __aexit__(self, *exc):
        await self.session.close()


# ══════════════════════════════════════════════════════════════════
# 1. Section creation + listing
# ══════════════════════════════════════════════════════════════════
async def test_section_creation_normalises_name():
    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="  Basic Techniques  ")
        assert sec.title == "Basic Techniques"
        assert sec.is_active is True
        assert sec.display_order == 0

        all_secs = await service.get_sections(module_id)
        assert [s.title for s in all_secs if s.id == sec.id] == ["Basic Techniques"]
        print("  [Airway CMS] 1. Section creation normalises name: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 2. Topic creation within a section
# ══════════════════════════════════════════════════════════════════
async def test_topic_creation_within_section():
    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Airway Topic Section")
        topic = await service.create_topic(module_id, parent_id=sec.id, title="Bag-Mask Ventilation")
        assert topic.parent_id == sec.id
        assert topic.title == "Bag-Mask Ventilation"
        assert topic.is_published is False  # new topics start as drafts
        assert topic.is_active is True

        topics = await service.get_topics(sec.id)
        assert [tb.title for tb in topics] == ["Bag-Mask Ventilation"]
        print("  [Airway CMS] 2. Topic creation within a section: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 3. Section → topic relationship
# ══════════════════════════════════════════════════════════════════
async def test_section_topic_relationship():
    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Relationship Section")
        t1 = await service.create_topic(module_id, parent_id=sec.id, title="Topic A")
        await service.create_topic(module_id, parent_id=sec.id, title="Topic B")

        fetched = await service.get_section(sec.id)
        assert len(fetched.children) == 2
        # ordered by display_order
        assert [t.title for t in fetched.children] == ["Topic A", "Topic B"]

        t1obj = await service.get_topic(t1.id)
        assert t1obj.parent_id == sec.id
        assert t1obj.title == "Topic A"
        print("  [Airway CMS] 3. Section → topic relationship: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 4. Draft topics hidden from normal users
# ══════════════════════════════════════════════════════════════════
async def test_draft_topics_hidden_from_users():
    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Draft Section")
        await service.create_topic(module_id, parent_id=sec.id, title="Draft Topic", is_published=False)

        visible = await service.get_visible_topics(sec.id)
        assert visible == [], "unpublished (draft) topics must not be visible to users"
        print("  [Airway CMS] 4. Draft topics hidden from users: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 5. Published + enabled topics visible
# ══════════════════════════════════════════════════════════════════
async def test_published_topics_visible_without_drafts():
    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Visible Section")
        await service.create_topic(module_id, parent_id=sec.id, title="Live Topic", is_published=True)
        await service.create_topic(module_id, parent_id=sec.id, title="Hidden Draft", is_published=False)

        visible = await service.get_visible_topics(sec.id)
        assert [t.title for t in visible] == ["Live Topic"]
        print("  [Airway CMS] 5. Published topics visible, drafts excluded: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 6. References separate per topic + formatting
# ══════════════════════════════════════════════════════════════════
async def test_references_separate_and_formatted():
    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Refs Section")
        t1 = await service.create_topic(module_id, parent_id=sec.id, title="Ref Topic 1")
        t2 = await service.create_topic(module_id, parent_id=sec.id, title="Ref Topic 2")

        await service.add_reference(
            content_node_id=t1.id,
            title="A classic paper",
            authors="Doe J, Smith A",
            journal="Airway Journal",
            year=2020,
            volume="12",
            pages="100-105",
            doi="10.1234/abc",
        )
        await service.add_reference(
            content_node_id=t2.id,
            title="Another topic ref",
            authors="Lee B",
            journal="Other Journal",
            year=2019,
        )

        refs1 = await service.get_references(t1.id)
        refs2 = await service.get_references(t2.id)
        assert len(refs1) == 1
        assert len(refs2) == 1
        # references are scoped to their topic, not shared
        assert refs1[0].title == "A classic paper"
        assert refs2[0].title == "Another topic ref"

        fmt = service.format_reference(refs1[0], 1)
        assert "[1]" in fmt
        assert "Doe J, Smith A" in fmt
        assert "A classic paper" in fmt
        assert "Airway Journal" in fmt
        assert "2020" in fmt
        assert "DOI: 10.1234/abc" in fmt

        # delete reference
        assert await service.delete_reference(refs1[0].id) is True
        assert await service.get_references(t1.id) == []
        print("  [Airway CMS] 6. References separate per topic + format: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 7. Media ordering when linking
# ══════════════════════════════════════════════════════════════════
async def test_media_linking_ordering():
    from src.models.media import Media

    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Media Section")
        topic = await service.create_topic(module_id, parent_id=sec.id, title="Media Topic")

        media_ids = []
        for i in range(3):
            media = Media(
                media_type="image",
                storage_path=f"airway/media_{i}.jpg",
                file_name=f"media_{i}.jpg",
                original_filename=f"media_{i}.jpg",
                title=f"media_{i}",
                uploaded_by=1,
            )
            service.session.add(media)
            await service.session.flush()
            media_ids.append(media.id)

        # a 4th media used solely to test the cover flag
        cover_media = Media(
            media_type="image",
            storage_path="airway/cover.jpg",
            file_name="cover.jpg",
            original_filename="cover.jpg",
            title="cover",
            uploaded_by=1,
        )
        service.session.add(cover_media)
        await service.session.flush()
        cover_media_id = cover_media.id
        await service.session.commit()

        # link in a non-sorted order to verify display_order append semantics
        for media_id in reversed(media_ids):
            await service.link_media(topic.id, media_id)
        await service.link_media(topic.id, cover_media_id, is_cover=True)

        linked = await service.get_topic_media(topic.id)
        assert len(linked) == 4
        titles = [lm.title for lm in linked]
        assert titles == ["media_2", "media_1", "media_0", "cover"], (
            f"media must be ordered by link order, got {titles}"
        )

        cover = await service.get_cover(topic.id)
        assert cover.id == cover_media_id, "cover must be the media linked with is_cover=True"
        print("  [Airway CMS] 7. Media linking ordering + cover: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 8. Editing a topic
# ══════════════════════════════════════════════════════════════════
async def test_edit_topic_title_and_rich_text():
    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Edit Section")
        topic = await service.create_topic(module_id, parent_id=sec.id, title="Old Title")

        await service.update_topic(topic.id, title="New Title", rich_text="**Rich** content")
        updated = await service.get_topic(topic.id)
        assert updated.title == "New Title"
        assert updated.rich_text == "**Rich** content"
        print("  [Airway CMS] 8. Edit topic title + rich text: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 9. Enable/disable semantics vs user visibility
# ══════════════════════════════════════════════════════════════════
async def test_enable_disable_affects_visibility():
    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Toggle Section")
        topic = await service.create_topic(
            module_id, parent_id=sec.id, title="Toggle Me", is_published=True
        )

        assert [t.title for t in await service.get_visible_topics(sec.id)] == ["Toggle Me"]

        # disable the topic -> hidden from users
        await service.update_topic(topic.id, is_active=False)
        assert await service.get_visible_topics(sec.id) == []

        # disable the section -> its topics hidden too (entire section hidden)
        await service.update_topic(topic.id, is_active=True)
        await service.update_section(sec.id, is_active=False)
        active_names = [s.title for s in await service.get_sections(module_id, active_only=True)]
        assert sec.title not in active_names, "inactive sections must be hidden from users"
        assert sec.title in [s.title for s in await service.get_sections(module_id)], (
            "inactive sections still exist for admins"
        )
        print("  [Airway CMS] 9. Enable/disable semantics: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 10. Deletion (topic + section cascade)
# ══════════════════════════════════════════════════════════════════
async def test_deletion_topic_and_section_cascade():
    from sqlalchemy import select

    from src.models.content_node import ContentNode
    from src.models.content_node_reference import ContentNodeReference

    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Delete Section")
        t1 = await service.create_topic(module_id, parent_id=sec.id, title="Delete Me 1")
        await service.create_topic(module_id, parent_id=sec.id, title="Delete Me 2")
        await service.add_reference(content_node_id=t1.id, title="Ref to delete")

        # delete a single topic -> its references cascade
        await service.delete_topic(t1.id)
        assert await service.get_topic(t1.id) is None
        remaining = (
            await service.session.execute(
                select(ContentNodeReference).where(ContentNodeReference.content_node_id == t1.id)
            )
        ).scalars().all()
        assert remaining == [], "references must cascade on topic delete"

        # delete the whole section -> all remaining topics cascade
        await service.delete_section(sec.id)
        assert await service.get_section(sec.id) is None
        orphaned = (
            await service.session.execute(
                select(ContentNode).where(ContentNode.parent_id == sec.id)
            )
        ).scalars().all()
        assert orphaned == [], "topics must cascade on section delete"
        print("  [Airway CMS] 10. Deletion topic + section cascade: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 11. Reordering (swap)
# ══════════════════════════════════════════════════════════════════
async def test_reordering_sections_and_topics():
    from src.handlers.admin import _load_order_items, _swap_order_items

    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        s1 = await service.create_section(module_id, name="Order A")
        s2 = await service.create_section(module_id, name="Order B")
        s3 = await service.create_section(module_id, name="Order C")

    # Move s3 up one: swap it with s2 (root order becomes A, C, B).
    await _swap_order_items("tree_node", s3.id, s2.id, 0, module_id=module_id)

    async with _SessionCtx() as service:
        names = [
            s.title
            for s in await service.get_sections(module_id)
            if s.id in (s1.id, s2.id, s3.id)
        ]
    assert names == ["Order A", "Order C", "Order B"], f"unexpected section order {names}"

    # swapping an item with itself is a no-op (edge-of-list move semantics)
    ordered = await _load_order_items("tree_node", 0, module_id)
    await _swap_order_items("tree_node", ordered[0][0], ordered[0][0], 0, module_id=module_id)
    await _swap_order_items("tree_node", ordered[-1][0], ordered[-1][0], 0, module_id=module_id)
    ordered2 = await _load_order_items("tree_node", 0, module_id)
    assert ordered2 == ordered, "self-swap must not change the order"

    # topic ordering within a section
    async with _SessionCtx() as service:
        t1 = await service.create_topic(module_id, parent_id=s1.id, title="Topic 1")
        t2 = await service.create_topic(module_id, parent_id=s1.id, title="Topic 2")

    await _swap_order_items("tree_node", t2.id, t1.id, s1.id)
    async with _SessionCtx() as service:
        titles = [t.title for t in await service.get_topics(s1.id)]
    assert titles == ["Topic 2", "Topic 1"], f"unexpected topic order {titles}"
    print("  [Airway CMS] 11. Reordering sections + topics: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 12. Back-navigation state (user_data remembers active section)
# ══════════════════════════════════════════════════════════════════
async def test_back_navigation_remembers_section():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.handlers.content_tree import tree_topic_view_callback

    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Nav Section")
        topic = await service.create_topic(
            module_id, parent_id=sec.id, title="Nav Topic", is_published=True, rich_text="Body"
        )

    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=1),
        data=f"tree.topic.view:{topic.id}",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    context = SimpleNamespace(bot=AsyncMock(), user_data={"language_code": "en"})

    update = SimpleNamespace(callback_query=query)
    await tree_topic_view_callback(update, context)

    # handler stores the topic's parent (section) id for back navigation
    assert context.user_data.get("tree_view_topic_parent") == sec.id, (
        "user_data must remember the active section for back-nav"
    )
    # and renders the topic view (references/topic content) via the keyboard
    edit_kwargs = query.edit_message_text.await_args.kwargs
    assert "Nav Topic" in edit_kwargs["text"]
    print("  [Airway CMS] 12. Back-nav remembers active section: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 13. Admin access gating
# ══════════════════════════════════════════════════════════════════
async def test_admin_access_gating(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.config import settings
    from src.handlers.content_tree import tree_admin_callback

    # Non-admin user -> access denied, admin panel not shown.
    monkeypatch.setattr(settings, "admin_ids", [999], raising=False)

    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=1),  # not in admin_ids
        data="treeadmin",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    context = SimpleNamespace(bot=AsyncMock(), user_data={"language_code": "en"})

    await tree_admin_callback(SimpleNamespace(callback_query=query), context)

    denied_kwargs = query.edit_message_text.await_args.kwargs
    assert "Access denied" in denied_kwargs["text"].lower() or "denied" in denied_kwargs["text"].lower(), (
        f"non-admin must be denied, got {denied_kwargs['text']!r}"
    )

    # Admin user -> admin panel rendered with the main keyboard.
    query2 = SimpleNamespace(
        message=SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock()),
        from_user=SimpleNamespace(id=999),
        data="treeadmin",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    await tree_admin_callback(SimpleNamespace(callback_query=query2), context)
    admin_kwargs = query2.edit_message_text.await_args.kwargs
    assert admin_kwargs.get("reply_markup") is not None, "admin panel must carry its keyboard"
    assert "Content Tree" in admin_kwargs["text"]
    print("  [Airway CMS] 13. Admin access gating: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 14. Rich Text — viewer escapes raw HTML (Issue 2); existing plain-text topics work
# ══════════════════════════════════════════════════════════════════
async def test_topic_view_escapes_raw_html_and_keeps_plain_text():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.handlers.content_tree import tree_topic_view_callback

    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="RT Section")
        tricky = await service.create_topic(
            module_id, parent_id=sec.id, title="Math <now>", is_published=True,
            rich_text="A < b & c > d",  # raw text with HTML-special chars, no entities
        )
        plain = await service.create_topic(
            module_id, parent_id=sec.id, title="Plain Topic", is_published=True,
            rich_text="Just text",
        )

    async def render(topic_id):
        message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
        query = SimpleNamespace(
            message=message,
            from_user=SimpleNamespace(id=1),
            data=f"tree.topic.view:{topic_id}",
            answer=AsyncMock(),
            edit_message_text=AsyncMock(),
        )
        context = SimpleNamespace(bot=AsyncMock(), user_data={"language_code": "en"})
        await tree_topic_view_callback(SimpleNamespace(callback_query=query), context)
        return query.edit_message_text.await_args.kwargs

    kwargs = await render(tricky.id)
    text = kwargs["text"]
    # Title and body must be HTML-escaped, never injected raw.
    assert "Math &lt;now&gt;" in text, f"title must be escaped, got {text!r}"
    assert "A &lt; b &amp; c &gt; d" in text, f"body must be escaped, got {text!r}"
    # No raw HTML-special characters leak through.
    assert "< b &" not in text, "raw '< b &' must not appear in output"
    # Not double-escaped either.
    assert "&amp;lt;" not in text and "&amp;amp;" not in text

    # Existing plain-text topics still render verbatim.
    plain_kwargs = await render(plain.id)
    assert "Just text" in plain_kwargs["text"]
    print("  [Airway CMS] 14. Rich-text viewer escapes raw HTML; plain text intact: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 15. Rich Text — viewer renders stored entities (Issue 2)
# ══════════════════════════════════════════════════════════════════
async def test_topic_view_renders_stored_entities():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from telegram import MessageEntity

    from src.handlers.content_tree import tree_topic_view_callback
    from src.utils.entity_utils import encode_section_content

    bold_entities = [MessageEntity(type="bold", offset=0, length=7)]
    encoded = encode_section_content("Hello WORLD", bold_entities)

    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="RT Entity Section")
        topic = await service.create_topic(
            module_id, parent_id=sec.id, title="Entity Topic", is_published=True,
            rich_text=encoded,
        )

    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=1),
        data=f"tree.topic.view:{topic.id}",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    context = SimpleNamespace(bot=AsyncMock(), user_data={"language_code": "en"})
    await tree_topic_view_callback(SimpleNamespace(callback_query=query), context)

    text = query.edit_message_text.await_args.kwargs["text"]
    assert "<b>Hello W</b>ORLD" in text, f"stored bold entity must render as <b>, got {text!r}"
    print("  [Airway CMS] 15. Rich-text viewer renders stored entities: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 16. REGRESSION: Airway topic view offers a Gallery button only when
#     the topic has images, and the media actually render through the
#     tree.gal: gallery flow (content_node_media).
# ══════════════════════════════════════════════════════════════════
async def test_airway_topic_view_offers_gallery_button_with_images():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.handlers.content_tree import tree_topic_view_callback

    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Gal Section")
        topic = await service.create_topic(
            module_id, parent_id=sec.id, title="Gal Topic", is_published=True, rich_text="Body"
        )
        no_img = await service.create_topic(
            module_id, parent_id=sec.id, title="NoImg Topic", is_published=True, rich_text="Body"
        )

        from src.models.media import Media
        for i in range(2):
            media = Media(
                media_type="image",
                storage_path=f"gallery/gt{i}.jpg",
                file_name=f"gt{i}.jpg",
                original_filename=f"gt{i}.jpg",
                title=f"gt{i}.jpg",
                file_id=f"FILEID-gt{i}",
                uploaded_by=1,
            )
            service.session.add(media)
            await service.session.flush()
            await service.link_media(topic.id, media.id)
        await service.session.commit()

    async def render(topic_id):
        message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
        query = SimpleNamespace(
            message=message,
            from_user=SimpleNamespace(id=1),
            data=f"tree.topic.view:{topic_id}",
            answer=AsyncMock(),
            edit_message_text=AsyncMock(),
        )
        context = SimpleNamespace(bot=AsyncMock(), user_data={"language_code": "en"})
        await tree_topic_view_callback(SimpleNamespace(callback_query=query), context)
        return query.edit_message_text.await_args.kwargs

    with_img = await render(topic.id)
    markup = with_img["reply_markup"].to_json() if with_img.get("reply_markup") else ""
    assert f"tree.gal:{topic.id}" in markup, "Airway topic with images must offer the Gallery button"

    without_img = await render(no_img.id)
    markup_no = without_img["reply_markup"].to_json() if without_img.get("reply_markup") else ""
    assert f"tree.gal:{no_img.id}" not in markup_no, "topic without images must not show the Gallery button"

    # End-to-end: tapping the Airway gallery button sends the linked images.
    from src.handlers.viewer import gallery_callback
    bot = AsyncMock()
    message = SimpleNamespace(chat=SimpleNamespace(id=100), reply_text=AsyncMock(), delete=AsyncMock())
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=1),
        data=f"tree.gal:{topic.id}",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    context = SimpleNamespace(bot=bot, user_data={"language_code": "en"})
    await gallery_callback(SimpleNamespace(callback_query=query), context)
    assert bot.send_media_group.await_count == 1, "airway gallery button must send the media group"
    media_items = bot.send_media_group.await_args.kwargs["media"]
    assert len(media_items) == 2, f"expected 2 airway images, got {len(media_items)}"
    assert [item.media for item in media_items] == ["FILEID-gt0", "FILEID-gt1"], (
        "airway media file_ids must be passed to Telegram"
    )
    query.edit_message_text.assert_not_awaited()
    print("  [Airway CMS] 16. Airway gallery button renders + sends content_node_media: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 17. UNIFIED EDITING: Edit Topic shows existing content first through
#     the shared global content-editing path (same workflow as Drugs).
# ══════════════════════════════════════════════════════════════════
async def test_airway_edit_start_shows_existing_formatted_content():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from telegram import MessageEntity

    from src.handlers.content_tree import tree_admin_edit_start
    from src.states.tree import TreePending
    from src.utils.entity_utils import encode_section_content

    encoded = encode_section_content(
        "Needles", [MessageEntity(type="bold", offset=0, length=7)]
    )
    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Edit Prompt Section")
        topic = await service.create_topic(
            module_id, parent_id=sec.id, title="Needles & Syringes", rich_text=encoded
        )

    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=1),
        data=f"treeadmin.edit:{topic.id}",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    context = SimpleNamespace(bot=AsyncMock(), user_data={"language_code": "en"})
    await tree_admin_edit_start(SimpleNamespace(callback_query=query), context)

    assert context.user_data.get("tree_target_id") == topic.id
    assert context.user_data.get("tree_pending") == TreePending.EDIT_RICH_TEXT

    kwargs = query.edit_message_text.await_args.kwargs
    assert kwargs.get("parse_mode") == "HTML"
    text = kwargs["text"]
    assert "<b>Needles</b>" in text, (
        f"existing rich-text content must render via the global pipeline, got {text!r}"
    )
    assert "Needles &amp; Syringes" in text, f"topic title must be HTML-escaped, got {text!r}"
    assert "Send the new content" in text, f"standard editor prompt expected, got {text!r}"
    print("  [Airway CMS] 17. Edit topic shows existing formatted content: PASS ✅")


async def test_airway_edit_start_shows_legacy_plain_text():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.handlers.content_tree import tree_admin_edit_start

    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Edit Plain Section")
        topic = await service.create_topic(
            module_id, parent_id=sec.id, title="Plain Legacy",
            rich_text="Plain body A < b & c",  # raw HTML-special chars, no entities
        )

    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=1),
        data=f"treeadmin.edit:{topic.id}",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    context = SimpleNamespace(bot=AsyncMock(), user_data={"language_code": "en"})
    await tree_admin_edit_start(SimpleNamespace(callback_query=query), context)

    text = query.edit_message_text.await_args.kwargs["text"]
    assert "Plain body A &lt; b &amp; c" in text, (
        f"legacy plain-text content must be shown (escaped for HTML), got {text!r}"
    )
    assert "No content yet" not in text, "existing plain text must not show the empty branch"
    print("  [Airway CMS] 18. Edit topic shows legacy plain text: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# 19. UNIFIED EDITING: saving edited content routes through the global
#     capture pipeline (entities survive; plain text stays plain).
# ══════════════════════════════════════════════════════════════════
async def test_airway_edit_save_preserves_entities_via_global_pipeline():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from telegram import MessageEntity

    from src.handlers.content_tree import tree_pending_message
    from src.states.tree import TreePending
    from src.utils.content import render_stored_content

    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Edit Save Section")
        topic = await service.create_topic(
            module_id, parent_id=sec.id, title="Save Topic", rich_text="Old body"
        )

    msg = SimpleNamespace(
        text="  New bold body  ",
        entities=[MessageEntity(type="bold", offset=2, length=8)],
        reply_text=AsyncMock(),
        chat=SimpleNamespace(id=100),
    )
    update = SimpleNamespace(message=msg, effective_user=SimpleNamespace(id=1))
    context = SimpleNamespace(
        bot=AsyncMock(),
        user_data={
            "language_code": "en",
            "tree_pending": TreePending.EDIT_RICH_TEXT,
            "tree_target_id": topic.id,
        },
    )
    await tree_pending_message(update, context)

    assert "tree_pending" not in context.user_data
    assert "tree_target_id" not in context.user_data
    msg.reply_text.assert_called_once()  # saved confirmation was shown

    async with _SessionCtx() as service:
        updated = await service.get_topic(topic.id)
    assert render_stored_content(updated.rich_text) == "<b>New bold</b> body"
    assert updated.title == "Save Topic", "editing content must not touch the title"
    print("  [Airway CMS] 19. Edited content saved via global pipeline (entities kept): PASS ✅")


async def test_airway_edit_save_plain_text_backward_compatible():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.handlers.content_tree import tree_pending_message
    from src.states.tree import TreePending

    module_id = await _airway_module_id()
    async with _SessionCtx() as service:
        sec = await service.create_section(module_id, name="Edit Plain Save Section")
        topic = await service.create_topic(
            module_id, parent_id=sec.id, title="Plain Save", rich_text="Old plain"
        )

    msg = SimpleNamespace(
        text="New plain content\nsecond line",
        entities=[],
        reply_text=AsyncMock(),
        chat=SimpleNamespace(id=100),
    )
    update = SimpleNamespace(message=msg, effective_user=SimpleNamespace(id=1))
    context = SimpleNamespace(
        bot=AsyncMock(),
        user_data={
            "language_code": "en",
            "tree_pending": TreePending.EDIT_RICH_TEXT,
            "tree_target_id": topic.id,
        },
    )
    await tree_pending_message(update, context)

    async with _SessionCtx() as service:
        updated = await service.get_topic(topic.id)
    assert updated.rich_text == "New plain content\nsecond line", (
        f"plain-text edit must stay plain (backward compatible), got {updated.rich_text!r}"
    )
    assert updated.title == "Plain Save"
    print("  [Airway CMS] 20. Plain-text edit saved as plain (backward compatible): PASS ✅")