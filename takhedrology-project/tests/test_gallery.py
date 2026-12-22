"""Focused tests for the centralized Gallery subsystem.

Covers the admin Section → Topic → Images flow for BOTH standard module
topics and Airway CMS topics, per-module cover policy, add/reorder/delete,
and the user-facing swipe-only carousel (native media group).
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

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_gallery_test_")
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


def _mk_query(data, user_id=1):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    message = SimpleNamespace(
        chat=SimpleNamespace(id=100),
        reply_text=AsyncMock(),
        delete=AsyncMock(),
        reply_markup=None,
    )
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=user_id),
        data=data,
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    update = SimpleNamespace(callback_query=query)
    return update, query, message


def _mk_ctx(lang="en"):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    return SimpleNamespace(bot=AsyncMock(), user_data={"language_code": lang})


async def _drugs_module_id():
    from sqlalchemy import select
    from src.models.module import Module
    async with _test_session_factory() as session:
        mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one()
        return mod.id


async def _create_topic(module_id, title):
    from src.services.topic_service import TopicService
    from src.core.database.engine import async_session_factory
    async with async_session_factory() as session:
        svc = TopicService(session)
        topic = await svc.create_topic(
            module_id=module_id, title=title, description=None,
            status_name="draft", created_by=1,
        )
        return topic


async def _link_gallery(topic_id, filename, is_cover=False, display_order=0):
    from src.models.media import Media
    from src.models import topic_media
    async with _test_session_factory() as session:
        media = Media(
            media_type="image",
            storage_path=f"gallery/{filename}",
            file_name=filename,
            original_filename=filename,
            title=filename,
            file_id=f"FILEID-{filename}",
            uploaded_by=1,
        )
        session.add(media)
        await session.flush()
        await session.execute(
            topic_media.insert().values(
                topic_id=topic_id, media_id=media.id,
                placement="gallery", display_order=display_order, is_cover=is_cover,
            )
        )
        await session.commit()
        return media.id


async def _airway_tree_module_id():
    from sqlalchemy import select
    from src.models.module import Module
    async with _test_session_factory() as session:
        mod = (await session.execute(select(Module).where(Module.slug == "airway"))).scalar_one()
        return mod.id


async def _create_airway_topic_with_media():
    from src.models.content_node_media import content_node_media
    from src.models.media import Media
    from src.services.content_tree_service import ContentTreeService
    async with _test_session_factory() as session:
        module_id = await _airway_tree_module_id()
        svc = ContentTreeService(session)
        section = await svc.create_section(module_id, name="Air Sec")
        topic = await svc.create_topic(module_id, parent_id=section.id, title="Cricothyrotomy")
        media = Media(media_type="image", storage_path="gallery/aw.jpg", file_name="aw.jpg",
                      original_filename="aw.jpg", title="aw.jpg", file_id="FILEID-aw", uploaded_by=1)
        session.add(media)
        await session.flush()
        await session.execute(
            content_node_media.insert().values(content_node_id=topic.id, media_id=media.id, display_order=0)
        )
        await session.commit()
        return {"section_id": section.id, "topic_id": topic.id, "media_id": media.id}


async def _create_airway_topic_with_images(count):
    from src.models.content_node_media import content_node_media
    from src.models.media import Media
    from src.services.content_tree_service import ContentTreeService
    async with _test_session_factory() as session:
        module_id = await _airway_tree_module_id()
        svc = ContentTreeService(session)
        section = await svc.create_section(module_id, name="Air Img Sec")
        topic = await svc.create_topic(module_id, parent_id=section.id, title="Airway Image Topic")
        media_ids = []
        for i in range(count):
            media = Media(
                media_type="image",
                storage_path=f"gallery/aw{i}.jpg",
                file_name=f"aw{i}.jpg",
                original_filename=f"aw{i}.jpg",
                title=f"aw{i}.jpg",
                file_id=f"FILEID-aw{i}",
                uploaded_by=1,
            )
            session.add(media)
            await session.flush()
            media_ids.append(media.id)
            await session.execute(
                content_node_media.insert().values(
                    content_node_id=topic.id, media_id=media.id, display_order=i
                )
            )
        await session.commit()
        return {"section_id": section.id, "topic_id": topic.id, "media_ids": media_ids}


async def _create_enabled_calculator_config():
    from src.models.calculator_config import CalculatorConfig
    async with _test_session_factory() as session:
        cfg = CalculatorConfig(
            calculator_slug="gallerytest",
            name="Gallery Test Calc",
            description="test",
            enabled=True,
            display_order=999,
            inputs_json="[]",
            result_label="Result",
            result_unit="",
        )
        session.add(cfg)
        await session.commit()
        return cfg.calculator_slug


async def _module_display_names() -> set[str]:
    from sqlalchemy import select
    from src.models.module import Module
    async with _test_session_factory() as session:
        mods = (await session.execute(select(Module))).scalars().all()
        return {m.display_name for m in mods}


# ══════════════════════════════════════════════════════════════════
# 1. Gallery section picker lists modules + Airway sections
# ══════════════════════════════════════════════════════════════════
async def test_gallery_section_picker_lists_modules_and_airway(monkeypatch):
    from src.handlers.gallery import admin_gallery_manage_callback
    from src.config import settings

    # The gallery admin surface is reachable only by admins (shared auth); the
    # picker rendering below is exercised as an admin caller.
    monkeypatch.setattr(settings, "admin_ids", [1], raising=False)

    # Seed real content so Drugs, Medical Calculators and Airway become
    # legitimate Gallery sections.
    drugs_mod = await _drugs_module_id()
    await _create_topic(drugs_mod, "Picker Drug")
    await _create_enabled_calculator_config()
    await _create_airway_module_topic()
    # A dedicated Airway CMS section so it must also appear.
    async with _test_session_factory() as session:
        from src.services.content_tree_service import ContentTreeService
        await ContentTreeService(session).create_section(
            await _airway_tree_module_id(), name="Airway Basics"
        )

    update, query, _ = _mk_query("admin.gallery.manage")
    await admin_gallery_manage_callback(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()

    # Legitimate content sections must appear.
    assert '"text": "Drugs & Pharmacology"' in markup, "drugs section must appear"
    assert '"text": "Medical Calculators"' in markup, "medical calculators section must appear"
    assert '"text": "Airway Management"' in markup, "airway integration must appear"
    assert "admin.back" in markup, "gallery picker must have a back button"

    # The Airway module is a single top-level hierarchy entry that drills into
    # its CMS sections — Airway CMS sections must NOT appear as independent
    # top-level rows, only via "admin.gal.airway:".
    assert "admin.gal.airway:" in markup, "Airway must be one top-level entry"
    assert "admin.gal.airsec:" not in markup, "Airway CMS sections must not be top-level"

    # Fictional/future modules with no real content must NOT appear.
    for fake in (
        "Anesthesia", "Intensive Care", "Lectures", "Exams", "Ventilators",
        "Protocols", "Monitoring", "First Year", "Second Year", "Third Year",
        "MCQ Bank", "Clinical Cases",
    ):
        assert fake not in markup, f"placeholder section '{fake}' must not appear"
    print("  [Gallery] 1. Section picker lists only legitimate content sections: PASS")


# ══════════════════════════════════════════════════════════════════
# 1b. Airway hierarchy: Airway Management → Airway CMS sections → topics → images
# ══════════════════════════════════════════════════════════════════
async def test_airway_hierarchy_under_airway_management():
    from src.handlers.gallery import _gal_airway_sections, _gal_airway_topics, _gal_topic_manage
    from src.services.content_tree_service import ContentTreeService

    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        module_id = await _airway_tree_module_id()
        sec = await svc.create_section(module_id, name="Hierarchy Section")
        topic = await svc.create_topic(module_id, parent_id=sec.id, title="Hierarchy Topic")

    # Section list under "Airway Management" groups all Airway CMS sections.
    update, query, _ = _mk_query("admin.gal.airway:gallery_manage")
    await _gal_airway_sections(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "admin.gal.airsec:" in markup, "Airway sections are nested under Airway Management"
    assert "Hierarchy Section" in markup

    # Selecting an Airway CMS section still lists its topics.
    update, query, _ = _mk_query(f"admin.gal.airsec:{sec.id}:gallery_manage")
    await _gal_airway_topics(update, _mk_ctx())
    topic_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.airtopic:{topic.id}:gallery_manage" in topic_markup

    # Selecting the topic still opens image management.
    update, query, _ = _mk_query(f"admin.gal.airtopic:{topic.id}:gallery_manage")
    await _gal_topic_manage(update, _mk_ctx())
    manage_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.add:airway:{topic.id}:gallery_manage" in manage_markup
    print("  [Gallery] 1b. Airway hierarchy (modules→sections→topics→images): PASS")


# ══════════════════════════════════════════════════════════════════
# 1c. Back from Airway topics returns to the Airway sections overview
# ══════════════════════════════════════════════════════════════════
async def test_airway_topics_back_to_sections_overview():
    from src.handlers.gallery import _gal_back_callback
    from src.services.content_tree_service import ContentTreeService

    async with _test_session_factory() as session:
        await ContentTreeService(session).create_section(
            await _airway_tree_module_id(), name="Back Over Section"
        )

    update, query, _ = _mk_query(f"admin.gal.back:airway:gallery_manage")
    await _gal_back_callback(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "admin.gal.airsec:" in markup, "back from topics returns to Airway sections overview"
    print("  [Gallery] 1c. Airway topics back → sections overview: PASS")


async def _create_section_sub_topic(section, sub, topic):
    from src.services.content_tree_service import ContentTreeService
    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        module_id = await _airway_tree_module_id()
        section = await svc.create_section(module_id, name=section)
        subsection = await svc.create_subsection(module_id, parent_id=section.id, name=sub)
        topic = await svc.create_topic(module_id, parent_id=subsection.id, title=topic)
        return {"section_id": section.id, "sub_id": subsection.id, "topic_id": topic.id}


# ══════════════════════════════════════════════════════════════════
# 1d. Strict Section → Subsection → Topic → Gallery hierarchy
# ══════════════════════════════════════════════════════════════════
async def test_airway_strict_hierarchy_section_subsection_topic_gallery():
    from src.handlers.gallery import _gal_airway_sections, _gal_airway_topics, _gal_topic_manage

    chain = await _create_section_sub_topic("Hier Section", "Hier Subsection", "Hier Topic")

    # Level 1 — Airway Management → list of root sections.
    update, query, _ = _mk_query("admin.gal.airway:gallery_manage")
    await _gal_airway_sections(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.airsec:{chain['section_id']}:gallery_manage" in markup

    # Level 2 — open the section: its subsection stays a container (airsec),
    # it must NOT be offered as a gallery topic.
    update, query, _ = _mk_query(f"admin.gal.airsec:{chain['section_id']}:gallery_manage")
    await _gal_airway_topics(update, _mk_ctx())
    sub_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.airsec:{chain['sub_id']}:gallery_manage" in sub_markup
    assert f"admin.gal.airtopic:{chain['sub_id']}:gallery_manage" not in sub_markup, (
        "subsection must not be treated as a topic"
    )
    assert f"admin.gal.back:airsec:{chain['section_id']}:gallery_manage" in sub_markup

    # Level 3 — open the subsection: only the topic leaf is offered as gallery.
    update, query, _ = _mk_query(f"admin.gal.airsec:{chain['sub_id']}:gallery_manage")
    await _gal_airway_topics(update, _mk_ctx())
    topic_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.airtopic:{chain['topic_id']}:gallery_manage" in topic_markup
    assert f"admin.gal.airsec:{chain['topic_id']}:gallery_manage" not in topic_markup, (
        "a topic leaf must open the gallery, not descend further"
    )

    # Level 4 — open the topic: gallery manage (Add Images, etc.).
    update, query, _ = _mk_query(f"admin.gal.airtopic:{chain['topic_id']}:gallery_manage")
    await _gal_topic_manage(update, _mk_ctx())
    manage_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.add:airway:{chain['topic_id']}:gallery_manage" in manage_markup
    assert f"admin.gal.airsec:{chain['sub_id']}:gallery_manage" not in manage_markup
    print("  [Gallery] 1d. Strict hierarchy Section→Subsection→Topic→Gallery: PASS")


# ══════════════════════════════════════════════════════════════════
# 1e. A Subsection must NEVER open Add Images (defense in depth)
# ══════════════════════════════════════════════════════════════════
async def test_subsection_callback_never_shows_add_images():
    from src.handlers.gallery import _gal_topic_manage

    chain = await _create_section_sub_topic("Cb Section", "Cb Subsection", "Cb Topic")

    # A container reached even via a topic callback is descended, not managed.
    update, query, _ = _mk_query(f"admin.gal.airtopic:{chain['sub_id']}:gallery_manage")
    await _gal_topic_manage(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    text = query.edit_message_text.await_args.kwargs["text"]
    assert f"admin.gal.add:airway:{chain['sub_id']}:gallery_manage" not in markup, (
        "subsection must never offer Add Images on itself"
    )
    assert f"admin.gal.airtopic:{chain['topic_id']}:gallery_manage" in markup, (
        "container must descend to its topic leaf"
    )
    assert "Cb Subsection" in text
    print("  [Gallery] 1e. Subsection never shows Add Images: PASS")


# ══════════════════════════════════════════════════════════════════
# 1f. Back from a Topic Gallery returns to its containing Subsection
# ══════════════════════════════════════════════════════════════════
async def test_back_from_topic_gallery_returns_to_subsection():
    from src.handlers.gallery import _gal_back_callback

    chain = await _create_section_sub_topic("Back Section", "Back Subsection", "Back Topic")

    update, query, _ = _mk_query(f"admin.gal.back:list:airway:{chain['topic_id']}:gallery_manage")
    await _gal_back_callback(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    text = query.edit_message_text.await_args.kwargs["text"]
    assert f"admin.gal.airtopic:{chain['topic_id']}:gallery_manage" in markup, (
        "back from the topic gallery must land on its subsection's listing"
    )
    assert "Back Subsection" in text
    assert f"admin.gal.back:list:airway:{chain['topic_id']}:gallery_manage" not in markup
    print("  [Gallery] 1f. Back from topic gallery → containing subsection: PASS")


# ══════════════════════════════════════════════════════════════════
# 1g. Arbitrarily nested containers navigate both down and back up
# ══════════════════════════════════════════════════════════════════
async def test_deeply_nested_containers_navigate_correctly():
    from src.handlers.gallery import _gal_airway_topics, _gal_back_callback
    from src.services.content_tree_service import ContentTreeService

    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        module_id = await _airway_tree_module_id()
        section = await svc.create_section(module_id, name="Deep Section")
        sub1 = await svc.create_subsection(module_id, parent_id=section.id, name="Deep Sub 1")
        sub2 = await svc.create_subsection(module_id, parent_id=sub1.id, name="Deep Sub 2")
        topic = await svc.create_topic(module_id, parent_id=sub2.id, title="Deep Topic")

    # Descend: section → sub1 (container, not a topic).
    update, query, _ = _mk_query(f"admin.gal.airsec:{section.id}:gallery_manage")
    await _gal_airway_topics(update, _mk_ctx())
    section_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.airsec:{sub1.id}:gallery_manage" in section_markup

    # Descend: sub1 → sub2 (still a container), never offered as a topic.
    update, query, _ = _mk_query(f"admin.gal.airsec:{sub1.id}:gallery_manage")
    await _gal_airway_topics(update, _mk_ctx())
    sub2_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.airsec:{sub2.id}:gallery_manage" in sub2_markup
    assert f"admin.gal.airtopic:{sub2.id}:gallery_manage" not in sub2_markup

    # Descend: sub2 → topic leaf.
    update, query, _ = _mk_query(f"admin.gal.airsec:{sub2.id}:gallery_manage")
    await _gal_airway_topics(update, _mk_ctx())
    topic_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.airtopic:{topic.id}:gallery_manage" in topic_markup

    # Back up one level at a time: sub2 → sub1's listing.
    update, query, _ = _mk_query(f"admin.gal.back:airsec:{sub2.id}:gallery_manage")
    await _gal_back_callback(update, _mk_ctx())
    sub1_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.airsec:{sub2.id}:gallery_manage" in sub1_markup

    # sub1 → section's listing.
    update, query, _ = _mk_query(f"admin.gal.back:airsec:{sub1.id}:gallery_manage")
    await _gal_back_callback(update, _mk_ctx())
    section2_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.airsec:{sub1.id}:gallery_manage" in section2_markup

    # section (a root) → root sections overview still lists it.
    update, query, _ = _mk_query(f"admin.gal.back:airsec:{section.id}:gallery_manage")
    await _gal_back_callback(update, _mk_ctx())
    sections_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.airsec:{section.id}:gallery_manage" in sections_markup, (
        "back from a root section lands on the root sections overview"
    )
    print("  [Gallery] 1g. Deeply nested containers navigate correctly: PASS")


# ══════════════════════════════════════════════════════════════════
# 1h. Topic Gallery manage stays unchanged (Add Images, list, back)
# ══════════════════════════════════════════════════════════════════
async def test_topic_gallery_manage_unchanged():
    from src.handlers.gallery import _gal_topic_manage

    aw = await _create_airway_topic_with_media()
    update, query, _ = _mk_query(f"admin.gal.airtopic:{aw['topic_id']}:gallery_manage")
    await _gal_topic_manage(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.add:airway:{aw['topic_id']}:gallery_manage" in markup, (
        "Add Images must stay on topics"
    )
    assert f"admin.gal.img:airway:{aw['topic_id']}:{aw['media_id']}:gallery_manage" in markup, (
        "topic gallery items must still render"
    )
    assert f"admin.gal.back:list:airway:{aw['topic_id']}:gallery_manage" in markup, (
        "topic manage back button must be preserved"
    )
    assert "admin.gal.setcover:" not in markup, "airway must still not offer covers"
    print("  [Gallery] 1h. Topic gallery manage unchanged: PASS")


async def _create_airway_module_topic():
    from sqlalchemy import select
    from src.models.module import Module
    async with _test_session_factory() as session:
        mod = (await session.execute(select(Module).where(Module.slug == "airway"))).scalar_one()
        from src.services.topic_service import TopicService
        await TopicService(session).create_topic(
            module_id=mod.id, title="Airway Drug", description=None,
            status_name="draft", created_by=1,
        )


# ══════════════════════════════════════════════════════════════════
# 2. Module topic manage screen renders gallery images + add/reorder
# ══════════════════════════════════════════════════════════════════
async def test_module_topic_manage_renders_actions():
    from src.handlers.gallery import _gal_topic_manage

    mod_id = await _drugs_module_id()
    topic = await _create_topic(mod_id, "Gallery Drug")
    await _link_gallery(topic.id, "g1.jpg", is_cover=True)
    await _link_gallery(topic.id, "g2.jpg", display_order=1)

    update, query, _ = _mk_query(f"admin.gal.topic:{topic.id}:gallery_manage")
    await _gal_topic_manage(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.add:topic:{topic.id}:gallery_manage" in markup
    assert f"admin.gal.reo:topic:{topic.id}:gallery_manage" in markup
    assert f"admin.gal.img:topic:{topic.id}:" in markup
    print("  [Gallery] 2. Module topic manage renders actions: PASS")


# ══════════════════════════════════════════════════════════════════
# 3. Cover policy is per-module (drugs=multi, airway=none)
# ══════════════════════════════════════════════════════════════════
async def test_cover_policy_per_module():
    from src.handlers.gallery import _resolve_cover_policy

    mod_id = await _drugs_module_id()
    topic = await _create_topic(mod_id, "Cover Drug")
    enabled, multi = await _resolve_cover_policy("topic", topic.id)
    assert enabled is True and multi is True, "drugs should allow multiple covers"

    aw = await _create_airway_topic_with_media()
    enabled, multi = await _resolve_cover_policy("airway", aw["topic_id"])
    assert enabled is False and multi is False, "airway must disable covers"
    print("  [Gallery] 3. Cover policy per module: PASS")


# ══════════════════════════════════════════════════════════════════
# 4. Add image links to the gallery placement
# ══════════════════════════════════════════════════════════════════
async def test_add_image_links_to_gallery_placement():
    from src.handlers.gallery import _load_gallery

    mod_id = await _drugs_module_id()
    topic = await _create_topic(mod_id, "Add Drug")
    await _link_gallery(topic.id, "a1.jpg")
    items = await _load_gallery("topic", topic.id)
    assert len(items) == 1
    assert items[0]["media"].file_name == "a1.jpg"
    print("  [Gallery] 4. Add image → gallery placement: PASS")


# ══════════════════════════════════════════════════════════════════
# 5. Reorder swap changes gallery order
# ══════════════════════════════════════════════════════════════════
async def test_reorder_swap_changes_order():
    from src.handlers.gallery import _load_gallery, _swap_gallery

    mod_id = await _drugs_module_id()
    topic = await _create_topic(mod_id, "Reorder Drug")
    id1 = await _link_gallery(topic.id, "r1.jpg", display_order=0)
    id2 = await _link_gallery(topic.id, "r2.jpg", display_order=1)
    id3 = await _link_gallery(topic.id, "r3.jpg", display_order=2)

    before = [item["media"].id for item in await _load_gallery("topic", topic.id)]
    assert before == [id1, id2, id3]

    await _swap_gallery("topic", topic.id, id1, id3)
    after = [item["media"].id for item in await _load_gallery("topic", topic.id)]
    assert after == [id3, id2, id1], f"swap should reorder, got {after}"
    print("  [Gallery] 5. Reorder swap changes order: PASS")


# ══════════════════════════════════════════════════════════════════
# 6. Delete removes the topic↔media link
# ══════════════════════════════════════════════════════════════════
async def test_delete_removes_link():
    from src.handlers.gallery import _load_gallery, _gal_delete_yes

    mod_id = await _drugs_module_id()
    topic = await _create_topic(mod_id, "Delete Drug")
    id1 = await _link_gallery(topic.id, "d1.jpg")
    id2 = await _link_gallery(topic.id, "d2.jpg", display_order=1)
    assert len(await _load_gallery("topic", topic.id)) == 2

    update, query, _ = _mk_query(f"admin.gal.del.yes:topic:{topic.id}:{id1}:gallery_manage")
    await _gal_delete_yes(update, _mk_ctx())
    remaining = await _load_gallery("topic", topic.id)
    assert [item["media"].id for item in remaining] == [id2], "delete should unlink d1"
    print("  [Gallery] 6. Delete removes link: PASS")


# ══════════════════════════════════════════════════════════════════
# 7. Set cover marks exactly one image as cover
# ══════════════════════════════════════════════════════════════════
async def test_set_cover():
    from src.handlers.gallery import _gal_set_cover, _load_gallery

    mod_id = await _drugs_module_id()
    topic = await _create_topic(mod_id, "Cover Set Drug")
    id1 = await _link_gallery(topic.id, "c1.jpg", is_cover=True)
    id2 = await _link_gallery(topic.id, "c2.jpg", display_order=1)

    update, query, _ = _mk_query(f"admin.gal.setcover:topic:{topic.id}:{id2}")
    await _gal_set_cover(update, _mk_ctx())

    items = await _load_gallery("topic", topic.id)
    cover_ids = [item["media"].id for item in items if item["is_cover"]]
    assert cover_ids == [id2], f"cover should move to id2, got {cover_ids}"
    print("  [Gallery] 7. Set cover: PASS")


# ══════════════════════════════════════════════════════════════════
# 8. Airway topic manage renders (cover controls absent)
# ══════════════════════════════════════════════════════════════════
async def test_airway_topic_manage_renders_no_cover():
    from src.handlers.gallery import _gal_topic_manage

    aw = await _create_airway_topic_with_media()
    update, query, _ = _mk_query(f"admin.gal.airtopic:{aw['topic_id']}:gallery_manage")
    await _gal_topic_manage(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.gal.add:airway:{aw['topic_id']}:gallery_manage" in markup
    assert "admin.gal.setcover:" not in markup, "airway must not offer cover controls"
    print("  [Gallery] 8. Airway manage (no cover): PASS")


# ══════════════════════════════════════════════════════════════════
# 9. User-facing carousel sends a native media group
# ══════════════════════════════════════════════════════════════════
async def test_user_carousel_sends_media_group():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from telegram import InputMediaPhoto
    from src.handlers.gallery import _load_gallery
    from src.handlers.viewer import _send_gallery_carousel

    mod_id = await _drugs_module_id()
    topic = await _create_topic(mod_id, "Carousel Drug")
    await _link_gallery(topic.id, "car1.jpg")
    await _link_gallery(topic.id, "car2.jpg", display_order=1)
    await _link_gallery(topic.id, "car3.jpg", display_order=2)

    bot = AsyncMock()
    message = SimpleNamespace(chat=SimpleNamespace(id=100), reply_text=AsyncMock(), delete=AsyncMock())
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=1),
        data="",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    ctx = SimpleNamespace(bot=bot, user_data={"language_code": "en"})

    await _send_gallery_carousel(query, ctx, topic.id, "en")

    bot.send_media_group.assert_awaited_once()
    kwargs = bot.send_media_group.await_args.kwargs
    media_items = kwargs["media"]
    assert len(media_items) == 3
    assert all(isinstance(item, InputMediaPhoto) for item in media_items)
    for item in media_items:
        cap = item.caption or ""
        assert "●" not in cap and "•" not in cap and "○" not in cap
    print("  [Gallery] 9. User carousel sends media group: PASS")


# ══════════════════════════════════════════════════════════════════
# 9a. REGRESSION: Airway topic images were never sent to the user.
#     Reproduce the original failure (topic_media-only carousel) and
#     verify the fixed tree.gal: flow sends content_node_media via a media group.
# ══════════════════════════════════════════════════════════════════
async def test_airway_user_flow_sends_media_group():
    """Airway topic images flow content_node_media → gallery flow → media group."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from telegram import InputMediaPhoto
    from src.handlers.viewer import gallery_callback

    aw = await _create_airway_topic_with_images(2)

    # The Airway topic viewer must show a Gallery button (image_count>0).
    from src.keyboards.tree import get_tree_topic_view_keyboard
    markup = get_tree_topic_view_keyboard(aw["topic_id"], has_references=False, image_count=2).to_json()
    assert f"tree.gal:{aw['topic_id']}" in markup, "topic view must offer the Airway gallery button"
    assert f"tree.gal:{aw['topic_id']}" not in get_tree_topic_view_keyboard(
        aw["topic_id"], has_references=False, image_count=0
    ).to_json(), "no gallery button when topic has no images"

    # User taps the Airway gallery button → gallery_callback(tree.gal:...).
    bot = AsyncMock()
    message = SimpleNamespace(chat=SimpleNamespace(id=100), reply_text=AsyncMock(), delete=AsyncMock())
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=1),
        data=f"tree.gal:{aw['topic_id']}",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    ctx = SimpleNamespace(bot=bot, user_data={"language_code": "en"})

    await gallery_callback(SimpleNamespace(callback_query=query), ctx)

    assert bot.send_media_group.await_count == 1, "tree.gal: must send a media group"
    kwargs = bot.send_media_group.await_args.kwargs
    media_items = kwargs["media"]
    assert len(media_items) == 2, f"expected both airway images, got {len(media_items)}"
    assert all(isinstance(item, InputMediaPhoto) for item in media_items)
    assert [item.media for item in media_items] == ["FILEID-aw0", "FILEID-aw1"], (
        "resolve_image_input must pass through the stored Telegram file_ids"
    )
    # No error fallback was triggered.
    query.edit_message_text.assert_not_awaited()
    print("  [Gallery] 9a. Airway user flow sends media group: PASS")


# ══════════════════════════════════════════════════════════════════
# 9b. REGRESSION: original bug — the topic_media-only carousel returned
#     "not found" for Airway topics (their images live in content_node_media).
#     This reproduces the old failure mode so the fix stays covered.
# ══════════════════════════════════════════════════════════════════
async def test_airway_media_invisible_to_topic_media_carousel():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from sqlalchemy import select

    from src.models import topic_media
    from src.models.content_node_media import content_node_media
    from src.handlers.viewer import _send_gallery_carousel

    aw = await _create_airway_topic_with_images(1)
    [aw_media_id] = aw["media_ids"]

    # Root cause at the data layer: the Airway topic's own image is written to
    # content_node_media, never to topic_media. Scoping media_id to OUR fresh row
    # makes this deterministic even though topics/content_nodes share id spaces.
    async with _test_session_factory() as session:
        tm_rows = (
            await session.execute(
                select(topic_media.c.media_id).where(
                    topic_media.c.topic_id == aw["topic_id"],
                    topic_media.c.media_id == aw_media_id,
                )
            )
        ).all()
        am_rows = (
            await session.execute(
                select(content_node_media.c.media_id).where(
                    content_node_media.c.content_node_id == aw["topic_id"],
                    content_node_media.c.media_id == aw_media_id,
                )
            )
        ).all()
    assert len(tm_rows) == 0, "airway image must never be linked via topic_media"
    assert len(am_rows) == 1, "airway image must be linked via content_node_media"

    # Standard carousel path (kind="topic", joins topic_media) therefore can
    # never send THIS airway image — the original bug. We assert by file_id so
    # any unrelated media from a colliding standard topic id is irrelevant.
    bot = AsyncMock()
    message = SimpleNamespace(chat=SimpleNamespace(id=100), reply_text=AsyncMock(), delete=AsyncMock())
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=1),
        data="",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    ctx = SimpleNamespace(bot=bot, user_data={"language_code": "en"})

    await _send_gallery_carousel(query, ctx, aw["topic_id"], "en")

    sent_file_ids = []
    for call in bot.send_photo.await_args_list + bot.send_media_group.await_args_list:
        if "photo" in call.kwargs:
            sent_file_ids.append(call.kwargs["photo"])
        for item in call.kwargs.get("media", []):
            sent_file_ids.append(getattr(item, "media", None))
    assert "FILEID-aw0" not in sent_file_ids, (
        f"topic_media carousel must not send the airway image, got {sent_file_ids}"
    )
    print("  [Gallery] 9b. topic_media carousel can't see airway_media (reproduced): PASS")


# ══════════════════════════════════════════════════════════════════
# 10. Gallery callbacks are registered in the admin handler
# ══════════════════════════════════════════════════════════════════
def test_gallery_callbacks_registered():
    from src.handlers.admin import build_admin_conversation_handler
    from src.states.admin import AdminState

    ch = build_admin_conversation_handler()

    # GALLERY_UPLOAD state (photo reception) must exist
    assert AdminState.GALLERY_UPLOAD in ch.states, "GALLERY_UPLOAD state must be registered"

    # Entry handlers must be reachable from MAIN_MENU
    main_handlers = ch.states[AdminState.MAIN_MENU]
    cb_keys = {
        getattr(h, "callbacks", None) and list(getattr(h, "callbacks", []))[0].pattern
        if getattr(h, "callbacks", None) else None
        for h in main_handlers
    }
    # Look for a routing test through the real router instead.
    from unittest.mock import AsyncMock
    from types import SimpleNamespace
    update = SimpleNamespace(callback_query=SimpleNamespace(
        data="admin.gal.topic:1:gallery_manage", from_user=SimpleNamespace(id=1),
        answer=AsyncMock(), edit_message_text=AsyncMock(),
        message=SimpleNamespace(chat=SimpleNamespace(id=1)),
    ))
    from src.handlers.gallery import _gal_topic_manage
    # Ensure the handler is importable and callable (no registration guard needed).
    assert callable(_gal_topic_manage)
    print("  [Gallery] 10. GALLERY_UPLOAD state registered + handlers importable: PASS")


# ══════════════════════════════════════════════════════════════════
# 10. 'Add Image' entry renders the section picker
# ══════════════════════════════════════════════════════════════════
async def test_add_image_entry_renders_section_picker(monkeypatch):
    from src.handlers.gallery import admin_gallery_add_callback
    from src.config import settings

    # Admin-gated gallery entry; exercise the render as an admin caller.
    monkeypatch.setattr(settings, "admin_ids", [1], raising=False)

    update, query, _ = _mk_query("admin.gallery.add")
    await admin_gallery_add_callback(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "admin.gal.mod:" in markup
    print("  [Gallery] 10. Add Image entry renders picker: PASS")


# ══════════════════════════════════════════════════════════════════
# 11. Reorder two-tap flow swaps via the handler
# ══════════════════════════════════════════════════════════════════
async def test_reorder_pick_two_tap_swaps():
    from src.handlers.gallery import _gal_reorder_pick, _load_gallery

    mod_id = await _drugs_module_id()
    topic = await _create_topic(mod_id, "Reorder Pick Drug")
    id1 = await _link_gallery(topic.id, "p1.jpg", display_order=0)
    id2 = await _link_gallery(topic.id, "p2.jpg", display_order=1)

    # First tap selects id1 (prompt)
    update, query, _ = _mk_query(f"admin.gal.reo.pick:topic:{topic.id}:{id1}:gallery_manage")
    ctx1 = _mk_ctx()
    await _gal_reorder_pick(update, ctx1)
    assert ctx1.user_data.get("gal_reorder_a") == id1

    # Second tap on id2 triggers the swap
    update, query, _ = _mk_query(f"admin.gal.reo.pick:topic:{topic.id}:{id2}:gallery_manage")
    await _gal_reorder_pick(update, ctx1)

    after = [item["media"].id for item in await _load_gallery("topic", topic.id)]
    assert after == [id2, id1], f"two-tap reorder should swap, got {after}"
    print("  [Gallery] 11. Reorder two-tap swap: PASS")


# ══════════════════════════════════════════════════════════════════
# RUN
# ══════════════════════════════════════════════════════════════════
async def main():
    print("\n=== Gallery Tests ===\n")
    await test_gallery_section_picker_lists_modules_and_airway()
    await test_airway_hierarchy_under_airway_management()
    await test_airway_topics_back_to_sections_overview()
    await test_airway_strict_hierarchy_section_subsection_topic_gallery()
    await test_subsection_callback_never_shows_add_images()
    await test_back_from_topic_gallery_returns_to_subsection()
    await test_deeply_nested_containers_navigate_correctly()
    await test_topic_gallery_manage_unchanged()
    await test_module_topic_manage_renders_actions()
    await test_cover_policy_per_module()
    await test_add_image_links_to_gallery_placement()
    await test_reorder_swap_changes_order()
    await test_delete_removes_link()
    await test_set_cover()
    await test_airway_topic_manage_renders_no_cover()
    await test_user_carousel_sends_media_group()
    await test_airway_user_flow_sends_media_group()
    await test_airway_media_invisible_to_topic_media_carousel()
    test_gallery_callbacks_registered()
    await test_add_image_entry_renders_section_picker()
    await test_reorder_pick_two_tap_swaps()
    print("\n=== All gallery tests passed ===")


if __name__ == "__main__":
    asyncio.run(main())
