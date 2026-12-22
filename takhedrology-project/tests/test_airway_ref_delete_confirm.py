"""Regression tests for the Content Tree safe two-step reference deletion.

Verifies that reference deletion requires an explicit Confirm step, that the
initial delete callback is admin-gated, that Cancel/Back never delete, that the
confirmation is bound to the intended reference id, that different object
types (section/topic/reference) cannot cross-trigger each other's deletion, and
that ordinary (non-admin) users cannot enter or confirm any deletion flow.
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

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_airway_ref_")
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
                telegram_id=ADMIN_ID, username="refadmin", first_name="Ref", last_name="Admin"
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
    from src.config import settings

    monkeypatch.setattr(settings, "admin_ids", [ADMIN_ID], raising=False)


@pytest.fixture(autouse=True)
def _clean_airway_tables():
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


async def _make_section(name="Ref Parent Section"):
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    async with _test_session_factory() as session:
        return await ContentTreeService(session).create_section(module_id, name=name)


async def _make_topic(section_id, title="Ref Parent Topic"):
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    async with _test_session_factory() as session:
        return await ContentTreeService(session).create_topic(module_id, parent_id=section_id, title=title)


async def _make_ref(topic_id, title="Ref To Delete"):
    from src.services.content_tree_service import ContentTreeService

    async with _test_session_factory() as session:
        return await ContentTreeService(session).add_reference(content_node_id=topic_id, title=title)


async def _count_all():
    from sqlalchemy import select

    from src.models.content_node import ContentNode
    from src.models.content_node_reference import ContentNodeReference

    async with _test_session_factory() as session:
        refs = (await session.execute(select(ContentNodeReference))).scalars().all()
        nodes = (await session.execute(select(ContentNode.id, ContentNode.node_type))).all()
        topics = sum(1 for _, ntype in nodes if ntype == "topic")
        secs = sum(1 for _, ntype in nodes if ntype == "section")
        return len(refs), topics, secs


# ══════════════════════════════════════════════════════════════════
# Reference deletion flow
# ══════════════════════════════════════════════════════════════════


async def test_ref_delete_opens_confirmation_not_delete():
    from src.handlers.content_tree import tree_ref_delete_callback

    sec = await _make_section()
    topic = await _make_topic(sec.id)
    ref = await _make_ref(topic.id, title="Ref Alpha")

    query = _query(f"treeadmin.ref.del:{ref.id}")
    ctx = _context()
    await tree_ref_delete_callback(_update(query), ctx)

    assert ctx.user_data.get("tree_del_ctx") == ("reference", ref.id), (
        "reference delete ctx must bind id/type"
    )
    kwargs = query.edit_message_text.await_args.kwargs
    assert "Ref Alpha" in kwargs["text"], "confirmation must identify the reference"
    assert kwargs.get("reply_markup") is not None, "confirmation must carry a keyboard"
    assert (await _count_all())[0] == 1, "initial delete press must NOT delete"


async def test_ref_confirm_deletes_intended_reference():
    from src.handlers.content_tree import tree_ref_delete_callback, tree_ref_delete_confirm

    sec = await _make_section()
    topic = await _make_topic(sec.id)
    ref1 = await _make_ref(topic.id, title="Ref One")
    _ = await _make_ref(topic.id, title="Ref Two")

    ctx = _context()
    await tree_ref_delete_callback(_update(_query(f"treeadmin.ref.del:{ref1.id}")), ctx)
    assert ctx.user_data.get("tree_del_ctx") == ("reference", ref1.id)

    confirm_query = _query(f"treeadmin.ref.del.confirm:{ref1.id}")
    await tree_ref_delete_confirm(_update(confirm_query), ctx)

    refs, topics, secs = await _count_all()
    assert refs == 1, "only the confirmed reference must be deleted"
    assert topics == 1, "topic must survive a reference delete"
    assert secs == 1, "section must survive a reference delete"
    assert "tree_del_ctx" not in ctx.user_data, "confirm must clear the delete ctx"


async def test_ref_cancel_does_not_delete():
    from src.handlers.content_tree import tree_admin_node_callback, tree_ref_delete_callback

    sec = await _make_section()
    topic = await _make_topic(sec.id)
    ref = await _make_ref(topic.id, title="Ref Cancel")

    ctx = _context()
    await tree_ref_delete_callback(_update(_query(f"treeadmin.ref.del:{ref.id}")), ctx)
    before = (await _count_all())[0]

    # Cancel target is the topic detail callback (treeadmin.topic:<id>).
    cancel_query = _query(f"treeadmin.topic:{topic.id}")
    await tree_admin_node_callback(_update(cancel_query), ctx)

    assert (await _count_all())[0] == before, "cancel must NOT delete"
    assert "tree_del_ctx" not in ctx.user_data, "cancel must clear the delete ctx"


async def test_ref_back_navigation_does_not_delete():
    from src.handlers.content_tree import tree_admin_callback, tree_ref_delete_callback

    sec = await _make_section()
    topic = await _make_topic(sec.id)
    ref = await _make_ref(topic.id, title="Ref Back")

    ctx = _context()
    await tree_ref_delete_callback(_update(_query(f"treeadmin.ref.del:{ref.id}")), ctx)
    before = (await _count_all())[0]

    await tree_admin_callback(_update(_query("treeadmin")), ctx)

    assert (await _count_all())[0] == before, "back/navigation away must NOT delete"
    assert "tree_del_ctx" not in ctx.user_data, "navigation away must clear the delete ctx"


# ══════════════════════════════════════════════════════════════════
# Security: non-admins cannot enter or confirm any delete flow
# ══════════════════════════════════════════════════════════════════


async def test_non_admin_cannot_enter_reference_delete():
    from src.handlers.content_tree import tree_ref_delete_callback

    sec = await _make_section()
    topic = await _make_topic(sec.id)
    ref = await _make_ref(topic.id, title="Ref NoPerm")

    ctx = _context()
    query = _query(f"treeadmin.ref.del:{ref.id}", user_id=NON_ADMIN_ID)
    await tree_ref_delete_callback(_update(query), ctx)

    assert "tree_del_ctx" not in ctx.user_data, "non-admin must not enter delete confirmation"
    assert (await _count_all())[0] == 1, "non-admin must not delete"
    denied = query.edit_message_text.await_args.kwargs["text"]
    assert "denied" in denied.lower()


async def test_non_admin_cannot_confirm_reference_delete():
    from src.handlers.content_tree import tree_ref_delete_callback, tree_ref_delete_confirm

    sec = await _make_section()
    topic = await _make_topic(sec.id)
    ref = await _make_ref(topic.id, title="Ref NoPermConfirm")

    admin_ctx = _context()
    await tree_ref_delete_callback(_update(_query(f"treeadmin.ref.del:{ref.id}")), admin_ctx)
    assert admin_ctx.user_data.get("tree_del_ctx") == ("reference", ref.id)

    confirm_query = _query(f"treeadmin.ref.del.confirm:{ref.id}", user_id=NON_ADMIN_ID)
    await tree_ref_delete_confirm(_update(confirm_query), admin_ctx)

    assert (await _count_all())[0] == 1, "non-admin must not confirm deletion"


async def test_non_admin_cannot_enter_section_delete():
    from src.handlers.content_tree import tree_admin_delete_callback

    sec = await _make_section()
    query = _query(f"treeadmin.del:{sec.id}", user_id=NON_ADMIN_ID)
    ctx = _context()
    await tree_admin_delete_callback(_update(query), ctx)

    assert "tree_del_ctx" not in ctx.user_data, "non-admin must not enter section confirmation"
    assert (await _count_all())[2] == 1, "non-admin must not delete the section"


async def test_non_admin_cannot_enter_topic_delete():
    from src.handlers.content_tree import tree_admin_delete_callback

    sec = await _make_section()
    topic = await _make_topic(sec.id)
    query = _query(f"treeadmin.del:{topic.id}", user_id=NON_ADMIN_ID)
    ctx = _context()
    await tree_admin_delete_callback(_update(query), ctx)

    assert "tree_del_ctx" not in ctx.user_data, "non-admin must not enter topic confirmation"
    assert (await _count_all())[1] == 1, "non-admin must not delete the topic"


# ══════════════════════════════════════════════════════════════════
# Stale / cross-type confirmation safety
# ══════════════════════════════════════════════════════════════════


async def test_stale_ref_confirm_cannot_delete_other_reference():
    from src.handlers.content_tree import tree_ref_delete_callback, tree_ref_delete_confirm

    sec = await _make_section()
    topic = await _make_topic(sec.id)
    ref_a = await _make_ref(topic.id, title="Ref Stale A")
    ref_b = await _make_ref(topic.id, title="Ref Stale B")

    ctx = _context()
    await tree_ref_delete_callback(_update(_query(f"treeadmin.ref.del:{ref_a.id}")), ctx)
    assert ctx.user_data.get("tree_del_ctx") == ("reference", ref_a.id)

    # Stale confirm bound to ref_b (different id) must delete nothing.
    await tree_ref_delete_confirm(_update(_query(f"treeadmin.ref.del.confirm:{ref_b.id}")), ctx)

    assert (await _count_all())[0] == 2, "stale confirmation must not delete the wrong reference"
    assert "tree_del_ctx" not in ctx.user_data


async def test_ref_confirm_does_not_trigger_topic_or_section_deletion():
    from src.handlers.content_tree import tree_ref_delete_callback, tree_ref_delete_confirm

    sec = await _make_section()
    topic = await _make_topic(sec.id)
    ref = await _make_ref(topic.id, title="Ref Topic-Only")

    ctx = _context()
    await tree_ref_delete_callback(_update(_query(f"treeadmin.ref.del:{ref.id}")), ctx)
    await tree_ref_delete_confirm(_update(_query(f"treeadmin.ref.del.confirm:{ref.id}")), ctx)

    refs, topics, secs = await _count_all()
    assert refs == 0
    assert topics == 1, "reference confirm must not delete a topic"
    assert secs == 1, "reference confirm must not delete a section"


async def test_section_confirm_does_not_trigger_reference_deletion():
    from src.handlers.content_tree import (
        tree_admin_delete_callback,
        tree_admin_delete_confirm,
    )

    sec = await _make_section()
    topic = await _make_topic(sec.id)
    _ = await _make_ref(topic.id, title="Ref Under Section")

    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{sec.id}")), ctx)
    assert ctx.user_data.get("tree_del_ctx") == ("node", sec.id)

    # A topic is created under the section; a section confirm cascades it, but
    # it can never act directly as a reference delete.
    await tree_admin_delete_confirm(_update(_query(f"treeadmin.del.confirm:{sec.id}")), ctx)

    refs, topics, secs = await _count_all()
    assert secs == 0
    assert topics == 0
    assert refs == 0, "section cascade must also remove its topic's references"


async def test_topic_confirm_does_not_trigger_reference_deletion():
    from src.handlers.content_tree import (
        tree_admin_delete_callback,
        tree_admin_delete_confirm,
    )

    sec = await _make_section()
    topic = await _make_topic(sec.id)
    _ = await _make_ref(topic.id, title="Ref Under Topic")

    ctx = _context()
    await tree_admin_delete_callback(_update(_query(f"treeadmin.del:{topic.id}")), ctx)
    assert ctx.user_data.get("tree_del_ctx") == ("node", topic.id)

    await tree_admin_delete_confirm(_update(_query(f"treeadmin.del.confirm:{topic.id}")), ctx)

    refs, topics, secs = await _count_all()
    assert topics == 0
    assert refs == 0, "topic delete must cascade to its references"
    assert secs == 1, "section must survive"