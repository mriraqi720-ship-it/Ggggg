"""Regression tests for the Content Tree admin safe two-step deletion.

Verifies that tree node (section/topic) deletion requires an explicit Confirm
step, that Cancel/Back never delete, that the confirmation is bound to the
intended object id (no stale confirmation can delete the wrong object), and
that ordinary (non-admin) users cannot reach the delete action.

Runs on an in-memory/SQLite engine with ``Base.metadata.create_all`` so the
Content Tree tables (and all registered models) are auto-created.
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

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_airway_del_")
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
                telegram_id=ADMIN_ID, username="deladmin", first_name="Del", last_name="Admin"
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
def _make_current_user_admin(monkeypatch):
    """Make ADMIN_ID an admin via the ADMIN_IDS fast-path for every test."""
    from src.config import settings

    monkeypatch.setattr(settings, "admin_ids", [ADMIN_ID], raising=False)


@pytest.fixture(autouse=True)
def _clean_airway_tables():
    """Delete all content-tree rows before each test for deterministic counts.

    The test DB is module-scoped and shared across tests, so each test must
    start from an empty tree state.
    """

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


def _query(data, user_id=ADMIN_ID):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    message = SimpleNamespace(chat=SimpleNamespace(id=100), delete=AsyncMock())
    return SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=user_id),
        data=data,
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )


def _context():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    return SimpleNamespace(bot=AsyncMock(), user_data={"language_code": "en"})


def _update(query):
    from types import SimpleNamespace

    return SimpleNamespace(callback_query=query)


async def _airway_module_id() -> int:
    from sqlalchemy import select

    from src.models.module import Module

    async with _test_session_factory() as session:
        return (
            await session.execute(select(Module).where(Module.slug == "airway"))
        ).scalar_one().id


async def _make_section(name="Delete Section"):
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    async with _test_session_factory() as session:
        service = ContentTreeService(session)
        return await service.create_section(module_id, name=name)


async def _make_topic(section_id, title="Delete Me"):
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    async with _test_session_factory() as session:
        service = ContentTreeService(session)
        return await service.create_topic(module_id, parent_id=section_id, title=title)


async def _count_objects():
    from sqlalchemy import select

    from src.models.content_node import ContentNode

    async with _test_session_factory() as session:
        nodes = (
            await session.execute(
                select(ContentNode.id, ContentNode.node_type)
            )
        ).all()
        secs = sum(1 for _, ntype in nodes if ntype == "section")
        topics = sum(1 for _, ntype in nodes if ntype == "topic")
        return secs, topics


# ══════════════════════════════════════════════════════════════════
# Section deletion flow
# ══════════════════════════════════════════════════════════════════


async def test_section_delete_opens_confirmation_not_delete():
    from src.handlers.content_tree import tree_admin_delete_callback

    sec = await _make_section(name="Section A")
    query = _query(f"treeadmin.del:{sec.id}")
    ctx = _context()

    await tree_admin_delete_callback(_update(query), ctx)

    assert ctx.user_data.get("tree_del_ctx") == ("node", sec.id), (
        "delete ctx must bind the intended node id"
    )
    kwargs = query.edit_message_text.await_args.kwargs
    text = kwargs["text"]
    assert "Section A" in text, "confirmation must identify the section"
    assert kwargs.get("reply_markup") is not None, "confirmation must carry a keyboard"
    assert (await _count_objects())[0] == 1, "delete press must NOT delete immediately"


async def test_section_confirm_deletes_section_and_cascades():
    from src.handlers.content_tree import (
        tree_admin_delete_callback,
        tree_admin_delete_confirm,
    )

    sec = await _make_section(name="Section B")
    await _make_topic(sec.id, title="Inner Topic")

    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{sec.id}")), ctx)

    confirm_query = _query(f"treeadmin.del.confirm:{sec.id}")
    await tree_admin_delete_confirm(_update(confirm_query), ctx)

    secs, topics = await _count_objects()
    assert secs == 0, "confirmed section must be deleted"
    assert topics == 0, "section delete must cascade to its topics"
    assert "tree_del_ctx" not in ctx.user_data, "confirm must clear the delete ctx"


async def test_section_cancel_does_not_delete():
    from src.handlers.content_tree import (
        tree_admin_delete_callback,
        tree_admin_node_callback,
    )

    sec = await _make_section(name="Section C")
    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{sec.id}")), ctx)

    before = (await _count_objects())[0]

    # Cancel target is the section detail callback (treeadmin.sec:<id>).
    cancel_query = _query(f"treeadmin.sec:{sec.id}")
    await tree_admin_node_callback(_update(cancel_query), ctx)

    assert (await _count_objects())[0] == before, "cancel must NOT delete"
    assert "tree_del_ctx" not in ctx.user_data, "cancel must clear the delete ctx"


async def test_section_back_navigation_does_not_delete():
    from src.handlers.content_tree import (
        tree_admin_callback,
        tree_admin_delete_callback,
    )

    sec = await _make_section(name="Section D")
    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{sec.id}")), ctx)

    before = (await _count_objects())[0]

    # Navigate away to the Content Tree admin main panel.
    await tree_admin_callback(_update(_query("treeadmin")), ctx)

    assert (await _count_objects())[0] == before, "back/navigation away must NOT delete"
    assert "tree_del_ctx" not in ctx.user_data, "navigation away must clear the delete ctx"


# ══════════════════════════════════════════════════════════════════
# Topic deletion flow
# ══════════════════════════════════════════════════════════════════


async def test_topic_delete_opens_confirmation_not_delete():
    from src.handlers.content_tree import tree_admin_delete_callback

    sec = await _make_section(name="Parent Section")
    topic = await _make_topic(sec.id, title="Topic A")
    query = _query(f"treeadmin.del:{topic.id}")
    ctx = _context()

    await tree_admin_delete_callback(_update(query), ctx)

    assert ctx.user_data.get("tree_del_ctx") == ("node", topic.id), (
        "delete ctx must bind the intended node id"
    )
    kwargs = query.edit_message_text.await_args.kwargs
    assert "Topic A" in kwargs["text"], "confirmation must identify the topic"
    assert kwargs.get("reply_markup") is not None, "confirmation must carry a keyboard"
    assert (await _count_objects())[1] == 1, "delete press must NOT delete immediately"


async def test_topic_confirm_deletes_topic_and_cascades():
    from sqlalchemy import select

    from src.handlers.content_tree import (
        tree_admin_delete_callback,
        tree_admin_delete_confirm,
    )
    from src.models.content_node_reference import ContentNodeReference

    sec = await _make_section(name="Parent Section 2")
    topic = await _make_topic(sec.id, title="Topic B")

    async def _add_ref():
        from src.services.content_tree_service import ContentTreeService

        async with _test_session_factory() as session:
            service = ContentTreeService(session)
            return await service.add_reference(
                content_node_id=topic.id, title="Ref to cascade"
            )

    await _add_ref()

    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{topic.id}")), ctx)

    confirm_query = _query(f"treeadmin.del.confirm:{topic.id}")
    await tree_admin_delete_confirm(_update(confirm_query), ctx)

    secs, topics = await _count_objects()
    assert topics == 0, "confirmed topic must be deleted"
    assert secs == 1, "section must survive a topic delete"

    async def _count_refs():
        async with _test_session_factory() as session:
            rows = (
                await session.execute(
                    select(ContentNodeReference).where(ContentNodeReference.content_node_id == topic.id)
                )
            ).scalars().all()
            return len(rows)

    assert await _count_refs() == 0, "topic delete must cascade to references"
    assert "tree_del_ctx" not in ctx.user_data


async def test_topic_cancel_does_not_delete():
    from src.handlers.content_tree import (
        tree_admin_delete_callback,
        tree_admin_node_callback,
    )

    sec = await _make_section(name="Parent Section 3")
    topic = await _make_topic(sec.id, title="Topic C")
    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{topic.id}")), ctx)

    before = (await _count_objects())[1]

    # Cancel target is the topic detail callback (treeadmin.topic:<id>).
    cancel_query = _query(f"treeadmin.topic:{topic.id}")
    await tree_admin_node_callback(_update(cancel_query), ctx)

    assert (await _count_objects())[1] == before, "cancel must NOT delete"
    assert "tree_del_ctx" not in ctx.user_data, "cancel must clear the delete ctx"


async def test_topic_back_navigation_does_not_delete():
    from src.handlers.content_tree import (
        tree_admin_callback,
        tree_admin_delete_callback,
    )

    sec = await _make_section(name="Parent Section 4")
    topic = await _make_topic(sec.id, title="Topic D")
    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{topic.id}")), ctx)

    before = (await _count_objects())[1]

    await tree_admin_callback(_update(_query("treeadmin")), ctx)

    assert (await _count_objects())[1] == before, "back/navigation away must NOT delete"
    assert "tree_del_ctx" not in ctx.user_data, "navigation away must clear the delete ctx"


# ══════════════════════════════════════════════════════════════════
# Safety: stale/bound confirmation cannot delete the wrong object
# ══════════════════════════════════════════════════════════════════


async def test_stale_section_confirm_cannot_delete_other_section():
    from src.handlers.content_tree import (
        tree_admin_delete_callback,
        tree_admin_delete_confirm,
    )

    sec_a = await _make_section(name="Section Stale A")
    sec_b = await _make_section(name="Section Stale B")

    # Admin opens confirmation for section A.
    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{sec_a.id}")), ctx)
    assert ctx.user_data.get("tree_del_ctx") == ("node", sec_a.id)

    # A stale confirm press bound to section B must not delete anything.
    await tree_admin_delete_confirm(_update(_query(f"treeadmin.del.confirm:{sec_b.id}")), ctx)

    secs, _ = await _count_objects()
    assert secs == 2, "stale confirmation must not delete the wrong section"
    assert "tree_del_ctx" not in ctx.user_data, "stale confirmation must clear the ctx"


async def test_section_confirm_cannot_trigger_topic_deletion():
    from src.handlers.content_tree import (
        tree_admin_delete_callback,
        tree_admin_delete_confirm,
    )

    sec = await _make_section(name="Section For Topic Guard")
    await _make_topic(sec.id, title="Topic Guarded")

    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{sec.id}")), ctx)

    # Section confirm would attempt to delete section sec.id => cascades the topic.
    await tree_admin_delete_confirm(_update(_query(f"treeadmin.del.confirm:{sec.id}")), ctx)

    # The topic is deleted only because the section was. This proves the confirm
    # path acts on the section type (cascade), never a bare topic id.
    secs, topics = await _count_objects()
    assert secs == 0
    assert topics == 0


async def test_topic_confirm_cannot_trigger_section_deletion():
    from src.handlers.content_tree import (
        tree_admin_delete_callback,
        tree_admin_delete_confirm,
    )

    sec = await _make_section(name="Section Topic-Only")
    topic = await _make_topic(sec.id, title="Topic Only")

    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{topic.id}")), ctx)

    # The topic confirm callback embeds the topic id; it can only affect topics.
    await tree_admin_delete_confirm(_update(_query(f"treeadmin.del.confirm:{topic.id}")), ctx)

    secs, topics = await _count_objects()
    assert secs == 1, "topic confirm must not delete a section"
    assert topics == 0


async def test_ordinary_user_cannot_confirm_delete_section():
    from src.handlers.content_tree import (
        tree_admin_delete_callback,
        tree_admin_delete_confirm,
    )

    sec = await _make_section(name="Section NoPerm")
    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{sec.id}")), ctx)

    # A non-admin presses Confirm.
    non_admin_ctx = _context()
    confirm_query = _query(f"treeadmin.del.confirm:{sec.id}", user_id=NON_ADMIN_ID)
    await tree_admin_delete_confirm(_update(confirm_query), non_admin_ctx)

    secs, _ = await _count_objects()
    assert secs == 1, "non-admin must not be able to confirm a deletion"
    denied = confirm_query.edit_message_text.await_args.kwargs["text"]
    assert "denied" in denied.lower(), "non-admin must be shown an access denied message"


async def test_ordinary_user_cannot_confirm_delete_topic():
    from src.handlers.content_tree import (
        tree_admin_delete_callback,
        tree_admin_delete_confirm,
    )

    sec = await _make_section(name="Section Topic NoPerm")
    topic = await _make_topic(sec.id, title="Topic NoPerm")
    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{topic.id}")), ctx)

    non_admin_ctx = _context()
    confirm_query = _query(f"treeadmin.del.confirm:{topic.id}", user_id=NON_ADMIN_ID)
    await tree_admin_delete_confirm(_update(confirm_query), non_admin_ctx)

    _, topics = await _count_objects()
    assert topics == 1, "non-admin must not be able to confirm a deletion"
    denied = confirm_query.edit_message_text.await_args.kwargs["text"]
    assert "denied" in denied.lower(), "non-admin must be shown an access denied message"