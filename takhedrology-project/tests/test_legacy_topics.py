"""Tests for the temporary Legacy Topics admin migration area.

Verifies the Legacy Topics entry lists only unmoved topics, that the move flow
(Section → Subsection) reparents a topic while preserving its content, media
and references, that only admins can use the area, and that already-moved
topics are never re-touched.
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

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_legacy_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test.db")

_test_engine = create_async_engine(
    f"sqlite+aiosqlite:///{_TEST_DB_PATH}",
    echo=False,
    future=True,
    poolclass=NullPool,
)
_test_session_factory = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)

import src.core.database.engine as _engine_mod  # noqa: E402
import src.models  # noqa: F401, E402  (registers all models)
from src.core.database.base import Base  # noqa: E402
from src.core.database.seed import seed_all  # noqa: E402
from src.i18n import get_service  # noqa: E402

get_service()

ADMIN_ID = 1330250174
NON_ADMIN_ID = 999999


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
                telegram_id=ADMIN_ID, username="legacyadmin", first_name="Legacy", last_name="Admin"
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


@pytest.fixture(autouse=True)
def _make_me_admin(monkeypatch):
    """Let the admin id pass the is_admin fast-path for every test."""
    from src.config import settings

    monkeypatch.setattr(settings, "admin_ids", [ADMIN_ID], raising=False)


@pytest.fixture(autouse=True)
def _clean_tree():
    """Start each test from an empty content tree."""

    async def _clean():
        from sqlalchemy import delete

        from src.models.content_node import ContentNode
        from src.models.content_node_media import content_node_media
        from src.models.content_node_reference import ContentNodeReference

        async with _test_session_factory() as session:
            await session.execute(delete(content_node_media))
            await session.execute(delete(ContentNodeReference))
            await session.execute(delete(ContentNode))
            await session.commit()

    asyncio.run(_clean())
    yield


class _Ctx:
    """Async context manager exposing a session + service."""

    def __init__(self, svc_cls):
        from src.core.database.engine import async_session_factory

        self._factory = async_session_factory
        self._svc_cls = svc_cls
        self.session = None
        self.service = None

    async def __aenter__(self):
        self.session = await self._factory().__aenter__()
        self.service = self._svc_cls(self.session)
        return self.service

    async def __aexit__(self, *exc):
        await self.session.close()


def _mk_query(data, user_id=ADMIN_ID):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    message = SimpleNamespace(
        chat=SimpleNamespace(id=100),
        reply_text=AsyncMock(),
        delete=AsyncMock(),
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


async def _airway_module_id():
    from src.services.admin_service import AdminService

    async with _Ctx(AdminService) as service:
        mod = await service.get_module_by_slug("airway")
        assert mod is not None, "airway module must be seeded"
        return mod.id


async def _make_section():
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    async with _Ctx(ContentTreeService) as service:
        sec = await service.create_section(module_id, name="Legacy Section X")
        return sec.id


async def _make_subsection(section_id):
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    async with _Ctx(ContentTreeService) as service:
        sub = await service.create_subsection(module_id, section_id, name="Legacy Subsection Y")
        return sub.id


async def _make_topic(parent_id, title, rich_text=None, is_published=False):
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    async with _Ctx(ContentTreeService) as service:
        topic = await service.create_topic(
            module_id,
            parent_id,
            title=title,
            rich_text=rich_text,
            is_published=is_published,
        )
        return topic.id


def _markup(query):
    return query.edit_message_text.await_args.kwargs["reply_markup"].to_json()


def _text(query):
    return query.edit_message_text.await_args.kwargs["text"]


async def test_legacy_entry_visible_in_tree_admin_panel():
    """The migration area is reachable from the Content Tree admin panel."""
    from src.keyboards.tree import get_tree_admin_main_keyboard

    markup = get_tree_admin_main_keyboard(lang="en").to_json()
    assert "legacy.open" in markup


async def test_legacy_open_lists_only_unmoved_topics():
    """The list shows topics directly under a section, not nested ones."""
    from src.handlers.legacy_topics import legacy_admin_open

    module_id = await _airway_module_id()
    section_id = await _make_section()
    subsection_id = await _make_subsection(section_id)
    legacy_topic = await _make_topic(section_id, title="Legacy Heart", rich_text="body")
    moved_topic = await _make_topic(subsection_id, title="Already Nested")

    update, query, _ = _mk_query("legacy.open")
    context = _mk_ctx()
    context.user_data["tree_module_id"] = module_id
    await legacy_admin_open(update, context)

    markup = _markup(query)
    assert f"legacy.move:{legacy_topic}" in markup, "unmoved topic must offer Move"
    assert f"legacy.move:{moved_topic}" not in markup, "nested topic must not be legacy"
    assert "Legacy Heart" in markup


async def test_legacy_move_flow_preserves_content_and_reparents():
    """Section→Subsection move reparents the topic and keeps everything else."""
    from src.handlers.legacy_topics import (
        legacy_move_start,
        legacy_sec_pick,
        legacy_sub_pick,
    )
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    section_id = await _make_section()
    subsection_id = await _make_subsection(section_id)
    topic_id = await _make_topic(
        section_id, title="Old Laryngoscopy", rich_text="# Rich body", is_published=True
    )

    async with _Ctx(ContentTreeService) as svc:
        await svc.add_reference(
            content_node_id=topic_id,
            title="Airway Ref",
            authors="A. Author",
            journal="Airway J",
            year=2020,
        )
        media = _media_row(title="legacy cover")
        svc.session.add(media)
        await svc.session.flush()
        media_id = media.id
        await svc.link_media(topic_id, media_id, is_cover=True)

    context = _mk_ctx()
    context.user_data["tree_module_id"] = module_id

    # Step 1 — pick the Section
    update, query, _ = _mk_query(f"legacy.move:{topic_id}")
    await legacy_move_start(update, context)
    sec_markup = _markup(query)
    assert f"legacy.sec.pick:{topic_id}:{section_id}" in sec_markup

    # Step 2 — pick the Subsection
    update, query, _ = _mk_query(f"legacy.sec.pick:{topic_id}:{section_id}")
    await legacy_sec_pick(update, context)
    sub_markup = _markup(query)
    assert f"legacy.sub.pick:{topic_id}:{section_id}:{subsection_id}" in sub_markup

    # Step 3 — confirm the move
    update, query, _ = _mk_query(f"legacy.sub.pick:{topic_id}:{section_id}:{subsection_id}")
    await legacy_sub_pick(update, context)

    # Topic now lives under the subsection, everything else untouched.
    async with _Ctx(ContentTreeService) as svc:
        topic = await svc.get_topic(topic_id)
        assert topic is not None
        assert topic.parent_id == subsection_id
        assert topic.title == "Old Laryngoscopy"
        assert topic.rich_text == "# Rich body"
        assert topic.is_published is True
        refs = await svc.get_references(topic_id)
        assert len(refs) == 1 and refs[0].title == "Airway Ref"
        media = await svc.get_topic_media(topic_id)
        assert len(media) == 1 and media[0].title == "legacy cover"

    # Refreshed list no longer offers the moved topic.
    assert f"legacy.move:{topic_id}" not in _markup(query)


async def test_legacy_guard_blocks_non_admin():
    """Ordinary users get the access-denied screen and nothing changes."""
    from src.handlers.legacy_topics import legacy_admin_open
    from src.i18n import Keys, t
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    section_id = await _make_section()
    topic_id = await _make_topic(section_id, title="Protected Topic")

    update, query, _ = _mk_query("legacy.open", user_id=NON_ADMIN_ID)
    context = _mk_ctx()
    context.user_data["tree_module_id"] = module_id
    await legacy_admin_open(update, context)

    assert _text(query) == t(Keys.ADMIN_ACCESS_DENIED, lang="en")
    async with _Ctx(ContentTreeService) as svc:
        topic = await svc.get_topic(topic_id)
        assert topic.parent_id == section_id  # untouched


async def test_legacy_already_moved_is_not_retouched():
    """Moving an already-nested topic just refreshes the list."""
    from src.handlers.legacy_topics import legacy_move_start
    from src.i18n import Keys, t
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    section_id = await _make_section()
    subsection_id = await _make_subsection(section_id)
    topic_id = await _make_topic(subsection_id, title="Already Nested")

    context = _mk_ctx()
    context.user_data["tree_module_id"] = module_id
    update, query, _ = _mk_query(f"legacy.move:{topic_id}")
    await legacy_move_start(update, context)

    assert t(Keys.LEGACY_ALREADY_MOVED, lang="en") in _text(query)
    async with _Ctx(ContentTreeService) as svc:
        topic = await svc.get_topic(topic_id)
        assert topic.parent_id == subsection_id


async def test_legacy_section_without_subsection_prompts():
    """A section with no subsections explains how to proceed instead of moving."""
    from src.handlers.legacy_topics import legacy_move_start, legacy_sec_pick
    from src.i18n import Keys, t

    module_id = await _airway_module_id()
    section_id = await _make_section()
    topic_id = await _make_topic(section_id, title="Homeless Topic")

    context = _mk_ctx()
    context.user_data["tree_module_id"] = module_id

    update, query, _ = _mk_query(f"legacy.move:{topic_id}")
    await legacy_move_start(update, context)

    update, query, _ = _mk_query(f"legacy.sec.pick:{topic_id}:{section_id}")
    await legacy_sec_pick(update, context)

    assert t(Keys.LEGACY_NO_SUBSECTION, lang="en") in _text(query)
    assert f"legacy.move:{topic_id}" in _markup(query)


def _media_row(title):
    from src.models.media import Media

    return Media(
        media_type="image",
        storage_path=f"s3://legacy-migration/{title}.png",
        file_name=f"{title}.png",
        mime_type="image/png",
        file_size=1024,
        title=title,
        is_active=True,
    )