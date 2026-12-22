"""Dedicated tests for section image assignment, cover independence, and albums.

Tests the section_media junction table, admin section assignment flow,
native-album (MediaGroup) rendering, and cover-image-not-fallback invariant.
"""

import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# Set testing flag BEFORE any project imports
os.environ["TAKHEDROLOGY_TESTING"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_section_img_test_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test.db")

_test_engine = create_async_engine(
    f"sqlite+aiosqlite:///{_TEST_DB_PATH}",
    echo=False,
    future=True,
    poolclass=NullPool,
)
_test_session_factory = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)

import src.core.database.engine as _engine_mod

from src.core.database.base import Base
import src.models  # noqa: F401  (registers all models)
from src.core.database.seed import seed_all
from src.i18n import get_service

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


async def _create_topic(session, module_slug="drugs", title="Section Img Drug"):
    from sqlalchemy import select
    from src.models.module import Module
    from src.models.content_status import ContentStatus
    from src.models.topic import Topic
    from src.models.topic_section import TopicSection
    from src.models.user import User

    mod = (await session.execute(select(Module).where(Module.slug == module_slug))).scalar_one_or_none()
    status_obj = (await session.execute(select(ContentStatus).where(ContentStatus.name == "draft"))).scalar_one_or_none()
    user = (await session.execute(select(User).where(User.telegram_id == 1330250174))).scalar_one_or_none()

    slug = f"test-{title.lower().replace(' ', '-')}"
    topic = Topic(
        slug=slug,
        title=title,
        module_id=mod.id,
        status_id=status_obj.id,
        created_by=user.id,
    )
    session.add(topic)
    await session.flush()

    gs = TopicSection(topic_id=topic.id, section_key="general_info", section_data="General info content")
    session.add(gs)
    await session.flush()

    return topic


async def _create_media(session, topic_id, filename="img.jpg", is_cover=False):
    from src.models.media import Media
    from src.models import topic_media

    media = Media(
        media_type="image",
        storage_path=f"test/section_img/{filename}",
        file_name=filename,
        original_filename=filename,
        title=filename,
        uploaded_by=1,
    )
    session.add(media)
    await session.flush()

    stmt = topic_media.insert().values(
        topic_id=topic_id, media_id=media.id,
        placement="inline", display_order=0, is_cover=is_cover,
    )
    await session.execute(stmt)
    await session.flush()
    return media


async def _create_section(session, topic_id, key, data="Some content"):
    from src.models.topic_section import TopicSection
    sec = TopicSection(topic_id=topic_id, section_key=key, section_data=data)
    session.add(sec)
    await session.flush()
    return sec


# ══════════════════════════════════════════════════════════════════
# TEST 1: Assigning an image to a section
# ══════════════════════════════════════════════════════════════════
async def test_assign_image_to_section():
    from src.repositories.section_media_repository import SectionMediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Assign Test")
        media = await _create_media(session, topic.id, "assign.jpg")
        section = await _create_section(session, topic.id, "dosage", "Dosage info")

        sm_repo = SectionMediaRepository(session)
        await sm_repo.assign_to_section(section.id, media.id)
        await session.commit()

        assigned_id = await sm_repo.get_section_for_media(media.id)
        assert assigned_id == section.id, f"Expected section {section.id}, got {assigned_id}"

        images = await sm_repo.get_images(section.id)
        assert len(images) == 1
        assert images[0].id == media.id

    print("  [Section Images] 1. Assign image to section: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 2: Removing section assignment
# ══════════════════════════════════════════════════════════════════
async def test_remove_section_assignment():
    from src.repositories.section_media_repository import SectionMediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Remove Assign Test")
        media = await _create_media(session, topic.id, "remove.jpg")
        section = await _create_section(session, topic.id, "dosage", "Dosage")

        sm_repo = SectionMediaRepository(session)
        await sm_repo.assign_to_section(section.id, media.id)
        await session.commit()

        assigned = await sm_repo.get_section_for_media(media.id)
        assert assigned == section.id

        await sm_repo.assign_to_section(None, media.id)
        await session.commit()

        assigned_after = await sm_repo.get_section_for_media(media.id)
        assert assigned_after is None, f"Expected None after removal, got {assigned_after}"

        images = await sm_repo.get_images(section.id)
        assert len(images) == 0

    print("  [Section Images] 2. Remove section assignment: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 3: Cover and section assignment are independent
# ══════════════════════════════════════════════════════════════════
async def test_cover_and_section_independent():
    from src.repositories.section_media_repository import SectionMediaRepository
    from src.repositories.media_repository import MediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Cover+Section Test")
        sec_dosage = await _create_section(session, topic.id, "dosage", "Dosage info")
        sec_indication = await _create_section(session, topic.id, "indications", "Indications info")

        img_a = await _create_media(session, topic.id, "cover_and_section.jpg", is_cover=True)
        img_b = await _create_media(session, topic.id, "section_only.jpg", is_cover=False)

        sm_repo = SectionMediaRepository(session)
        await sm_repo.assign_to_section(sec_dosage.id, img_a.id)
        await sm_repo.assign_to_section(sec_indication.id, img_b.id)
        await session.commit()

        media_repo = MediaRepository(session)
        cover = await media_repo.get_cover_for_topic(topic.id)
        assert cover is not None, "Cover should exist"
        assert cover.id == img_a.id, "Cover should be img_a"

        dos_images = await sm_repo.get_images(sec_dosage.id)
        assert len(dos_images) == 1
        assert dos_images[0].id == img_a.id

        ind_images = await sm_repo.get_images(sec_indication.id)
        assert len(ind_images) == 1
        assert ind_images[0].id == img_b.id

        assigned_a = await sm_repo.get_section_for_media(img_a.id)
        assert assigned_a == sec_dosage.id

        assigned_b = await sm_repo.get_section_for_media(img_b.id)
        assert assigned_b == sec_indication.id

        cover_of_a = await media_repo.get_media_for_topic_with_links(topic.id)
        a_link = next(link for link in cover_of_a if link["media"].id == img_a.id)
        assert a_link["is_cover"] is True

        b_link = next(link for link in cover_of_a if link["media"].id == img_b.id)
        assert b_link["is_cover"] is False

    print("  [Section Images] 3. Cover and section assignment independent: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 4: Section with no images
# ══════════════════════════════════════════════════════════════════
async def test_section_no_images():
    from src.repositories.section_media_repository import SectionMediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Empty Section Test")
        section = await _create_section(session, topic.id, "dosage", "Empty dosage")

        sm_repo = SectionMediaRepository(session)
        images = await sm_repo.get_images(section.id)
        assert len(images) == 0

        has = await sm_repo.section_has_images(section.id)
        assert has is False

        count = await sm_repo.count_images(section.id)
        assert count == 0

    print("  [Section Images] 4. Section with no images: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 5: Section with one image
# ══════════════════════════════════════════════════════════════════
async def test_section_one_image(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.config.settings import settings
    from src.handlers.proto import _render_section_with_images
    from src.repositories.section_media_repository import SectionMediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Single Image Section")
        section = await _create_section(session, topic.id, "dosage", "Dosage with one image")
        media = await _create_media(session, topic.id, "single.jpg")

        sm_repo = SectionMediaRepository(session)
        await sm_repo.assign_to_section(section.id, media.id)
        await session.commit()

        images = await sm_repo.get_images(section.id)
        assert len(images) == 1

        has = await sm_repo.section_has_images(section.id)
        assert has is True

    upload_root = Path(_TEST_DB_DIR) / "uploads"
    monkeypatch.setattr(settings, "media_upload_dir", str(upload_root))
    photo = upload_root / media.storage_path
    photo.parent.mkdir(parents=True, exist_ok=True)
    photo.write_bytes(b"\xff\xd8fake-jpeg-bytes")

    bot = AsyncMock()
    context = SimpleNamespace(bot=bot, user_data={})
    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    query = SimpleNamespace(message=message, from_user=SimpleNamespace(id=1))

    # Single image: one photo with the keyboard attached — no MediaGroup.
    await _render_section_with_images(
        query, context, topic.id, "dosage", images, "en", text="Dosage content",
    )

    bot.send_photo.assert_awaited_once()
    bot.send_media_group.assert_not_awaited()
    markup = bot.send_photo.await_args.kwargs["reply_markup"]
    assert markup is not None, "section keyboard must be attached to the single photo"
    flat_texts = [b.text for row in markup.inline_keyboard for b in row]
    dots = {"●", "•", "."}
    assert all(txt not in dots for txt in flat_texts), "no dot pagination buttons allowed"

    print("  [Section Images] 5. Section with one image: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 6: Section with multiple images
# ══════════════════════════════════════════════════════════════════
async def test_section_multiple_images(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from telegram import InputMediaPhoto

    from src.config.settings import settings
    from src.handlers.proto import _render_section_with_images
    from src.repositories.section_media_repository import SectionMediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Multi Image Section")
        section = await _create_section(session, topic.id, "dosage", "Dosage with 3 images")

        media1 = await _create_media(session, topic.id, "multi_1.jpg")
        media2 = await _create_media(session, topic.id, "multi_2.jpg")
        media3 = await _create_media(session, topic.id, "multi_3.jpg")

        sm_repo = SectionMediaRepository(session)
        await sm_repo.assign_to_section(section.id, media1.id)
        await sm_repo.assign_to_section(section.id, media2.id)
        await sm_repo.assign_to_section(section.id, media3.id)
        await session.commit()

        images = await sm_repo.get_images(section.id)
        assert len(images) == 3
        assert [m.id for m in images] == [media1.id, media2.id, media3.id]

    upload_root = Path(_TEST_DB_DIR) / "uploads"
    monkeypatch.setattr(settings, "media_upload_dir", str(upload_root))
    for m in images:
        p = upload_root / m.storage_path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\xff\xd8fake-jpeg-" + str(m.id).encode())

    bot = AsyncMock()
    context = SimpleNamespace(bot=bot, user_data={})
    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    query = SimpleNamespace(message=message, from_user=SimpleNamespace(id=1))

    section_text = "<b>Dosage</b>\nDosage content"
    await _render_section_with_images(
        query, context, topic.id, "dosage", images, "en", text=section_text,
    )

    # Multiple images must go out as ONE native MediaGroup album — the
    # client renders its built-in indicator; we never synthesize dots.
    bot.send_media_group.assert_awaited_once()
    group_kwargs = bot.send_media_group.await_args.kwargs
    assert "reply_markup" not in group_kwargs, "albums cannot carry inline keyboards"
    media_items = group_kwargs["media"]
    assert len(media_items) == 3
    assert all(isinstance(item, InputMediaPhoto) for item in media_items)
    # Caption rides on the first item only.
    assert media_items[0].caption == section_text
    assert media_items[1].caption is None
    assert media_items[2].caption is None
    for item in media_items:
        cap = item.caption or ""
        assert "●" not in cap and "•" not in cap and "○" not in cap

    # Section controls travel on a follow-up control message below the album.
    bot.send_message.assert_awaited_once()
    follow_kwargs = bot.send_message.await_args.kwargs
    markup = follow_kwargs["reply_markup"]
    assert markup is not None, "follow-up message must carry the section keyboard"
    flat = [(b.text, b.callback_data) for row in markup.inline_keyboard for b in row]
    assert any(cb == f"proto.view:{topic.id}" for _, cb in flat), "Back button must be present"
    assert all(txt not in {"●", "•"} for txt, _ in flat), "no dot pagination buttons allowed"

    print("  [Section Images] 6. Multiple images → native MediaGroup album: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 7: Multiple sections have independent image sets
# ══════════════════════════════════════════════════════════════════
async def test_multiple_sections_independent_images():
    from src.repositories.section_media_repository import SectionMediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Independent Sections")
        sec_a = await _create_section(session, topic.id, "dosage", "Dosage content")
        sec_b = await _create_section(session, topic.id, "indications", "Indications content")
        sec_c = await _create_section(session, topic.id, "side_effects", "Side effects content")

        img_a1 = await _create_media(session, topic.id, "dosage_1.jpg")
        img_a2 = await _create_media(session, topic.id, "dosage_2.jpg")
        img_b1 = await _create_media(session, topic.id, "indication_1.jpg")
        img_c1 = await _create_media(session, topic.id, "side_1.jpg")
        img_c2 = await _create_media(session, topic.id, "side_2.jpg")
        img_c3 = await _create_media(session, topic.id, "side_3.jpg")

        sm_repo = SectionMediaRepository(session)
        await sm_repo.assign_to_section(sec_a.id, img_a1.id)
        await sm_repo.assign_to_section(sec_a.id, img_a2.id)
        await sm_repo.assign_to_section(sec_b.id, img_b1.id)
        await sm_repo.assign_to_section(sec_c.id, img_c1.id)
        await sm_repo.assign_to_section(sec_c.id, img_c2.id)
        await sm_repo.assign_to_section(sec_c.id, img_c3.id)
        await session.commit()

        dos_images = await sm_repo.get_images(sec_a.id)
        assert len(dos_images) == 2
        assert {i.id for i in dos_images} == {img_a1.id, img_a2.id}

        ind_images = await sm_repo.get_images(sec_b.id)
        assert len(ind_images) == 1
        assert ind_images[0].id == img_b1.id

        side_images = await sm_repo.get_images(sec_c.id)
        assert len(side_images) == 3

        assigned_a1 = await sm_repo.get_section_for_media(img_a1.id)
        assert assigned_a1 == sec_a.id
        assigned_b1 = await sm_repo.get_section_for_media(img_b1.id)
        assert assigned_b1 == sec_b.id
        assigned_c1 = await sm_repo.get_section_for_media(img_c1.id)
        assert assigned_c1 == sec_c.id

    print("  [Section Images] 7. Multiple sections independent image sets: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 8: Cover image NOT used as section image unless explicitly assigned
# ══════════════════════════════════════════════════════════════════
async def test_cover_not_fallback_section_image():
    from src.repositories.section_media_repository import SectionMediaRepository
    from src.repositories.media_repository import MediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="No Cover Fallback")
        sec_dosage = await _create_section(session, topic.id, "dosage", "Dosage content")
        sec_indication = await _create_section(session, topic.id, "indications", "Indications content")

        cover_img = await _create_media(session, topic.id, "cover_only.jpg", is_cover=True)
        section_img = await _create_media(session, topic.id, "dosage_img.jpg", is_cover=False)

        sm_repo = SectionMediaRepository(session)
        await sm_repo.assign_to_section(sec_dosage.id, section_img.id)
        await session.commit()

        dosage_images = await sm_repo.get_images(sec_dosage.id)
        assert len(dosage_images) == 1
        assert dosage_images[0].id == section_img.id
        assert dosage_images[0].id != cover_img.id

        indication_images = await sm_repo.get_images(sec_indication.id)
        assert len(indication_images) == 0

        cover_assigned = await sm_repo.get_section_for_media(cover_img.id)
        assert cover_assigned is None, "Cover should NOT be assigned to any section"

        media_repo = MediaRepository(session)
        cover = await media_repo.get_cover_for_topic(topic.id)
        assert cover is not None
        assert cover.id == cover_img.id

    print("  [Section Images] 8. Cover NOT fallback for sections: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 9: Sections keep independent, ordered image sets (album sources)
# ══════════════════════════════════════════════════════════════════
async def test_sections_keep_independent_ordered_sets():
    from src.repositories.section_media_repository import SectionMediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Independent Ordered Sets")
        sec_a = await _create_section(session, topic.id, "dosage", "Dosage content")
        sec_b = await _create_section(session, topic.id, "indications", "Indications content")

        img_a1 = await _create_media(session, topic.id, "dosage_1.jpg")
        img_a2 = await _create_media(session, topic.id, "dosage_2.jpg")
        img_b1 = await _create_media(session, topic.id, "indication_1.jpg")

        sm_repo = SectionMediaRepository(session)
        await sm_repo.assign_to_section(sec_a.id, img_a1.id)
        await sm_repo.assign_to_section(sec_a.id, img_a2.id)
        await sm_repo.assign_to_section(sec_b.id, img_b1.id)
        await session.commit()

        dos_images = await sm_repo.get_images(sec_a.id)
        assert len(dos_images) == 2
        assert dos_images[0].id == img_a1.id
        assert dos_images[1].id == img_a2.id

        ind_images = await sm_repo.get_images(sec_b.id)
        assert len(ind_images) == 1
        assert ind_images[0].id == img_b1.id

    print("  [Section Images] 9. Independent ordered section image sets: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# ADMIN UI: Section picker keyboard
# ══════════════════════════════════════════════════════════════════
async def test_section_assignment_keyboard():
    from src.keyboards.editor import get_section_assignment_keyboard

    sections = [
        {"id": 1, "title": "General Info"},
        {"id": 2, "title": "Indications"},
        {"id": 3, "title": "Dosage"},
    ]

    kb = get_section_assignment_keyboard(
        topic_id=10, media_id=5, sections=sections,
        current_section_id=2, lang="en",
    )

    assert kb is not None
    assert len(kb.inline_keyboard) > 0

    flat_buttons = [btn for row in kb.inline_keyboard for btn in row]
    section_buttons = [b for b in flat_buttons if "sec_set" in b.callback_data]
    assert len(section_buttons) == 4

    current_btn = next(b for b in section_buttons if "sec_set:10:5:2" in b.callback_data)
    assert current_btn.text.endswith(" *"), f"Current section should have *, got: {current_btn.text}"

    no_section_btn = next(b for b in section_buttons if "none" in b.callback_data)
    assert no_section_btn is not None

    print("  [Section Images] Admin: section assignment keyboard: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# ADMIN UI: Media list shows section badge
# ══════════════════════════════════════════════════════════════════
async def test_media_list_shows_section_badge():
    from src.keyboards.editor import get_media_list_keyboard
    from src.repositories.section_media_repository import SectionMediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Badge Test")
        section = await _create_section(session, topic.id, "dosage", "Dosage")
        media = await _create_media(session, topic.id, "badge.jpg")

        sm_repo = SectionMediaRepository(session)
        await sm_repo.assign_to_section(section.id, media.id)
        await session.commit()

        media_links_raw = []
        from sqlalchemy import select
        from src.models.media import Media
        from src.models import topic_media

        result = await session.execute(
            select(Media, topic_media.c.is_cover, topic_media.c.display_order)
            .join(topic_media, Media.id == topic_media.c.media_id)
            .where(topic_media.c.topic_id == topic.id, Media.is_active.is_(True))
        )
        for row in result:
            media_links_raw.append({
                "media": row[0],
                "is_cover": row[1],
                "display_order": row[2],
            })

        assigned_section_id = await sm_repo.get_section_for_media(media.id)
        section_names = {media.id: "Dosage"} if assigned_section_id else {}

        kb = get_media_list_keyboard(topic.id, media_links_raw, lang="en", section_names=section_names)
        flat = [btn for row in kb.inline_keyboard for btn in row]
        sec_btns = [b for b in flat if "editor.med.sec:" in b.callback_data]
        assert len(sec_btns) == 1
        assert "Dosage" in sec_btns[0].text

    print("  [Section Images] Admin: media list section badge: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# REPOSITORY: assign_to_section detaches first
# ══════════════════════════════════════════════════════════════════
async def test_reassign_section():
    from src.repositories.section_media_repository import SectionMediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Reassign Test")
        sec_a = await _create_section(session, topic.id, "dosage", "Dosage")
        sec_b = await _create_section(session, topic.id, "indications", "Indications")
        media = await _create_media(session, topic.id, "reassign.jpg")

        sm_repo = SectionMediaRepository(session)
        await sm_repo.assign_to_section(sec_a.id, media.id)
        await session.commit()

        assert await sm_repo.get_section_for_media(media.id) == sec_a.id

        await sm_repo.assign_to_section(sec_b.id, media.id)
        await session.commit()

        assert await sm_repo.get_section_for_media(media.id) == sec_b.id

        sec_a_images = await sm_repo.get_images(sec_a.id)
        assert len(sec_a_images) == 0, "Image should have been detached from section A"

        sec_b_images = await sm_repo.get_images(sec_b.id)
        assert len(sec_b_images) == 1
        assert sec_b_images[0].id == media.id

    print("  [Section Images] Repository: reassign detaches first: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# RUN
# ══════════════════════════════════════════════════════════════════

async def main():
    print("\n=== Section Image Tests ===\n")
    await test_assign_image_to_section()
    await test_remove_section_assignment()
    await test_cover_and_section_independent()
    await test_section_no_images()
    await test_section_one_image()
    await test_section_multiple_images()
    await test_multiple_sections_independent_images()
    await test_cover_not_fallback_section_image()
    await test_sections_keep_independent_ordered_sets()
    await test_section_assignment_keyboard()
    await test_media_list_shows_section_badge()
    await test_reassign_section()
    print("\n=== All section image tests passed ===")


if __name__ == "__main__":
    asyncio.run(main())
