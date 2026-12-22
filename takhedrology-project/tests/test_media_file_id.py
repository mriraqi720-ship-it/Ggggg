"""Tests for Telegram file_id persistence on Media.

Verifies:
1. MediaService.download_from_telegram persists the incoming Telegram file_id.
2. New cover images display via the stored file_id.
3. New additional (section) images display via the stored file_id.
4. Reopening a Drug reuses the stored file_id (no local-file dependency).
5. Existing Media records without file_id still display via local-file fallback.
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

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_media_file_id_")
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


async def _create_topic(session, module_slug="drugs", title="FileId Drug"):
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


async def _create_media(session, topic_id, filename="img.jpg", *, file_id=None, is_cover=False):
    from src.models.media import Media
    from src.models import topic_media

    media = Media(
        media_type="image",
        storage_path=f"test/media_file_id/{filename}",
        file_id=file_id,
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
# TEST 1: download_from_telegram persists the Telegram file_id
# ══════════════════════════════════════════════════════════════════
async def test_download_from_telegram_persists_file_id():
    from unittest.mock import AsyncMock

    from src.core.database.engine import async_session_factory
    from src.repositories.media_repository import MediaRepository
    from src.services.media_service import MediaService

    bot = AsyncMock()
    telegram_file = AsyncMock()
    bot.get_file.return_value = telegram_file
    telegram_file.download_to_drive = AsyncMock()

    upload_root = Path(_TEST_DB_DIR) / "uploaddir"
    from src.config.settings import settings
    original_dir = settings.media_upload_dir
    settings.media_upload_dir = str(upload_root)
    try:
        async with async_session_factory() as session:
            svc = MediaService(MediaRepository(session))
            media_id = await svc.download_from_telegram(
                bot,
                "AgAC-test-file-id-12345",
                original_filename="propofol.jpg",
                mime_type="image/jpeg",
            )
            await session.commit()

            from src.models.media import Media
            from sqlalchemy import select
            media = (await session.execute(select(Media).where(Media.id == media_id))).scalar_one()

            assert media.file_id == "AgAC-test-file-id-12345", (
                f"file_id must be persisted, got {media.file_id!r}"
            )
            assert not media.file_id.endswith("-unexpected")
    finally:
        settings.media_upload_dir = original_dir

    print("  [Media file_id] 1. download_from_telegram persists file_id: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 2: New cover image displays via stored file_id (Drug overview)
# ══════════════════════════════════════════════════════════════════
async def test_new_cover_displays_via_file_id(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.config.settings import settings
    from src.handlers.proto import show_proto_overview
    from src.models.topic import Topic
    from src.models.module import Module
    from sqlalchemy import select

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Cover FileId")
        await _create_media(
            session, topic.id, "cover_fileid.jpg",
            file_id="AgAC-cover-file-id", is_cover=True,
        )
        await session.commit()

        mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one()
        topic_obj = (await session.execute(select(Topic).where(Topic.id == topic.id))).scalar_one()
        topic_obj.module = mod

    # Ensure no local file exists → file_id must carry the display.
    upload_root = Path(_TEST_DB_DIR) / "uploads"
    monkeypatch.setattr(settings, "media_upload_dir", str(upload_root))

    bot = AsyncMock()
    message = SimpleNamespace(
        chat=SimpleNamespace(id=100),
        delete=AsyncMock(),
    )
    query = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=1),
    )
    context = SimpleNamespace(bot=bot, user_data={"language_code": "en"})

    await show_proto_overview(query, context, topic_obj, "en")

    bot.send_photo.assert_awaited_once()
    sent_photo = bot.send_photo.await_args.kwargs["photo"]
    assert sent_photo == "AgAC-cover-file-id", (
        f"cover must use stored file_id, got {sent_photo!r}"
    )
    markup = bot.send_photo.await_args.kwargs.get("reply_markup")
    assert markup is not None, "cover photo must carry the nav keyboard"

    print("  [Media file_id] 2. New cover image displays via stored file_id: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 3: New additional (section) image displays via stored file_id
# ══════════════════════════════════════════════════════════════════
async def test_new_section_image_displays_via_file_id(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.config.settings import settings
    from src.handlers.proto import _render_section_with_images
    from src.repositories.section_media_repository import SectionMediaRepository

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Section FileId")
        section = await _create_section(session, topic.id, "dosage", "Dosage text")
        media = await _create_media(session, topic.id, "sec_fileid.jpg", file_id="AgAC-section-file-id")

        sm_repo = SectionMediaRepository(session)
        await sm_repo.assign_to_section(section.id, media.id)
        await session.commit()

        images = await sm_repo.get_images(section.id)
        assert len(images) == 1

    # No local file present → file_id must carry the display.
    upload_root = Path(_TEST_DB_DIR) / "uploads"
    monkeypatch.setattr(settings, "media_upload_dir", str(upload_root))

    bot = AsyncMock()
    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    query = SimpleNamespace(message=message, from_user=SimpleNamespace(id=1))
    context = SimpleNamespace(bot=bot, user_data={})

    await _render_section_with_images(
        query, context, topic.id, "dosage", images, "en", text="Dosage content",
    )

    bot.send_photo.assert_awaited_once()
    sent_photo = bot.send_photo.await_args.kwargs["photo"]
    assert sent_photo == "AgAC-section-file-id", (
        f"section image must use stored file_id, got {sent_photo!r}"
    )

    print("  [Media file_id] 3. New section image displays via stored file_id: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 4: Reopening a Drug reuses stored file_id (no local dependency)
# ══════════════════════════════════════════════════════════════════
async def test_reopen_drug_reuses_file_id(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.config.settings import settings
    from src.handlers.proto import show_proto_overview
    from src.models.topic import Topic
    from src.models.module import Module
    from sqlalchemy import select

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Reopen FileId")
        await _create_media(
            session, topic.id, "reopen_fileid.jpg",
            file_id="AgAC-reopen-file-id", is_cover=True,
        )
        await session.commit()

        mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one()
        topic_obj = (await session.execute(select(Topic).where(Topic.id == topic.id))).scalar_one()
        topic_obj.module = mod

    upload_root = Path(_TEST_DB_DIR) / "uploads"
    monkeypatch.setattr(settings, "media_upload_dir", str(upload_root))

    for _reopen in range(2):
        bot = AsyncMock()
        message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
        query = SimpleNamespace(message=message, from_user=SimpleNamespace(id=1))
        context = SimpleNamespace(bot=bot, user_data={"language_code": "en"})

        await show_proto_overview(query, context, topic_obj, "en")
        bot.send_photo.assert_awaited_once()
        assert bot.send_photo.await_args.kwargs["photo"] == "AgAC-reopen-file-id", (
            "reopen must reuse stored file_id"
        )

    print("  [Media file_id] 4. Reopen Drug reuses stored file_id: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 5: Existing Media without file_id falls back to local file
# ══════════════════════════════════════════════════════════════════
async def test_legacy_media_without_file_id_falls_back_to_local(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.config.settings import settings
    from src.handlers.proto import show_proto_overview
    from src.models.topic import Topic
    from src.models.module import Module
    from sqlalchemy import select

    async with _test_session_factory() as session:
        topic = await _create_topic(session, title="Legacy Fallback")
        await _create_media(
            session, topic.id, "legacy_cover.jpg", file_id=None, is_cover=True,
        )
        await session.commit()

        mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one()
        topic_obj = (await session.execute(select(Topic).where(Topic.id == topic.id))).scalar_one()
        topic_obj.module = mod

    upload_root = Path(_TEST_DB_DIR) / "uploads"
    monkeypatch.setattr(settings, "media_upload_dir", str(upload_root))
    # Create the local file (legacy storage) so the fallback path is exercisable.
    legacy_path = upload_root / "test/media_file_id/legacy_cover.jpg"
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    legacy_path.write_bytes(b"\xff\xd8fake-legacy-jpeg")

    bot = AsyncMock()
    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    query = SimpleNamespace(message=message, from_user=SimpleNamespace(id=1))
    context = SimpleNamespace(bot=bot, user_data={"language_code": "en"})

    await show_proto_overview(query, context, topic_obj, "en")

    bot.send_photo.assert_awaited_once()
    sent_photo = bot.send_photo.await_args.kwargs["photo"]
    # Fallback: the photo is the open local file handle, not a file_id string.
    assert not isinstance(sent_photo, str), "legacy media must not use a file_id string"

    print("  [Media file_id] 5. Legacy media without file_id → local-file fallback: PASS ✅")


# ══════════════════════════════════════════════════════════════════
# TEST 6: Migration h00000000001 upgrade / downgrade cycle
# ══════════════════════════════════════════════════════════════════
def test_media_file_id_migration_cycle(tmp_path, monkeypatch):
    import sqlite3

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    db_path = tmp_path / "mig_media.db"
    url = f"sqlite+aiosqlite:///{db_path}"

    # Build the full current schema from models, then drop media.file_id to
    # simulate the pre-h00000000001 state (revision g00000000001).
    sync_engine = create_engine(f"sqlite:///{db_path}")
    for table in Base.metadata.sorted_tables:
        table.create(bind=sync_engine)
    sync_engine.dispose()

    conn = sqlite3.connect(db_path)
    conn.execute("ALTER TABLE media DROP COLUMN file_id")
    conn.commit()
    conn.close()

    from src.config import settings
    monkeypatch.setattr(settings, "database_url", url, raising=False)

    cfg = Config("alembic.ini")
    cfg.set_main_option("script_location", "migrations")

    command.stamp(cfg, "g00000000001")
    command.upgrade(cfg, "h00000000001")

    conn = sqlite3.connect(db_path)
    media_cols = {r[1] for r in conn.execute("PRAGMA table_info(media)")}
    assert "file_id" in media_cols, "upgrade must add media.file_id"
    conn.close()

    # downgrade one step removes only the file_id column
    command.downgrade(cfg, "-1")

    conn = sqlite3.connect(db_path)
    media_cols = {r[1] for r in conn.execute("PRAGMA table_info(media)")}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert "file_id" not in media_cols, "downgrade must drop media.file_id"
    assert "calculator_contents" in tables, "unrelated tables must stay intact"

    print("  [Media file_id] 6. Migration h00000000001 upgrade/downgrade cycle: PASS ✅")