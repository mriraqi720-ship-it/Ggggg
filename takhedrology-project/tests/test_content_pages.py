"""Focused tests for multi-page Topics (internal pages within a Topic).

Covers the model/repo/service, the admin pages management (add / edit / seed
[Page 1] / toggle / delete / SWAP reorder), the user-facing page viewer
([Page 1], [Page 2], … with Previous / Next / jump menu), the admin-only
direct Edit Page control on the viewer, and the backward compat rule that
topics without pages render exactly as before.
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

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_pages_test_")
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
            from src.repositories.user_repository import UserRepository
            from src.services.user_service import UserService
            await UserService(session).get_or_create_user(
                telegram_id=1330250174, username="testadmin", first_name="Admin", last_name="Test"
            )
            admin_user = await UserRepository(session).get_by_telegram_id(1330250174)
            admin_role = await UserRepository(session).get_admin_role()
            await UserRepository(session).update_role(admin_user, admin_role)
            await session.commit()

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


def _mk_text_update(text, entities=()):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    return SimpleNamespace(
        effective_user=SimpleNamespace(id=1),
        message=SimpleNamespace(
            text=text,
            entities=entities,
            reply_text=AsyncMock(),
            chat=SimpleNamespace(id=100),
        ),
    )


async def _airway_module_id():
    from sqlalchemy import select
    from src.models.module import Module
    async with _test_session_factory() as session:
        mod = (await session.execute(select(Module).where(Module.slug == "airway"))).scalar_one()
        return mod.id


async def _make_published_topic(title="Airway Assessment", rich_text=None):
    from src.services.content_tree_service import ContentTreeService
    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        module_id = await _airway_module_id()
        section = await svc.create_section(module_id, name="Section")
        subsection = await svc.create_subsection(module_id, parent_id=section.id, name="Subsection")
        topic = await svc.create_topic(module_id, parent_id=subsection.id, title=title, rich_text=rich_text)
        await svc.update_topic(topic.id, is_published=True)
        return {"section_id": section.id, "sub_id": subsection.id, "topic_id": topic.id}


async def _add_page(topic_id, text, is_active=True):
    from src.services.content_tree_service import ContentTreeService
    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        page = await svc.create_page(topic_id, rich_text=text, is_active=is_active)
        return page


async def _get_pages(topic_id):
    from src.services.content_tree_service import ContentTreeService
    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        return await svc.get_pages(topic_id)


# ══════════════════════════════════════════════════════════════════
# Model / repository / service
# ══════════════════════════════════════════════════════════════════


async def test_pages_created_in_order_and_retrieved():
    chain = await _make_published_topic()
    for i, text in enumerate(["alpha", "beta", "gamma"]):
        page = await _add_page(chain["topic_id"], text)
        assert page.display_order == i
    pages = await _get_pages(chain["topic_id"])
    assert [p.rich_text for p in pages] == ["alpha", "beta", "gamma"]
    assert [p.display_order for p in pages] == [0, 1, 2]


async def test_update_and_delete_page():
    chain = await _make_published_topic()
    page = await _add_page(chain["topic_id"], "old")
    from src.services.content_tree_service import ContentTreeService
    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        assert await svc.update_page(page.id, rich_text="new") is True
        assert (await svc.get_page(page.id)).rich_text == "new"
        assert await svc.delete_page(page.id) is True
        assert await svc.get_page(page.id) is None


async def test_active_only_filter():
    chain = await _make_published_topic()
    await _add_page(chain["topic_id"], "on")
    await _add_page(chain["topic_id"], "off", is_active=False)
    async with _test_session_factory() as session:
        from src.services.content_tree_service import ContentTreeService
        svc = ContentTreeService(session)
        assert len(await svc.get_pages(chain["topic_id"], active_only=True)) == 1
        assert len(await svc.get_pages(chain["topic_id"], active_only=False)) == 2


async def test_topic_delete_cascades_pages():
    chain = await _make_published_topic()
    await _add_page(chain["topic_id"], "doomed")
    from src.services.content_tree_service import ContentTreeService
    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        await svc.delete_topic(chain["topic_id"])
    from sqlalchemy import func, select
    from src.models.content_node_page import ContentNodePage
    async with _test_session_factory() as session:
        count = (
            await session.execute(
                select(func.count()).where(
                    ContentNodePage.content_node_id == chain["topic_id"]
                )
            )
        ).scalar_one()
        assert count == 0


# ══════════════════════════════════════════════════════════════════
# User flow — viewer
# ══════════════════════════════════════════════════════════════════


async def test_topic_without_pages_renders_legacy():
    from src.handlers.content_tree import tree_topic_view_callback
    chain = await _make_published_topic(rich_text="legacy body")
    update, query, _ = _mk_query(f"tree.topic.view:{chain['topic_id']}")
    await tree_topic_view_callback(update, _mk_ctx())
    text = query.edit_message_text.await_args.kwargs["text"]
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "legacy body" in text
    assert "tree.topic.view" not in markup
    assert "tree.sec_back" in markup
    assert "[Page 1]" not in markup


async def test_topic_with_pages_opens_first_page():
    from src.handlers.content_tree import tree_topic_view_callback
    chain = await _make_published_topic(rich_text="legacy body (must not render)")
    await _add_page(chain["topic_id"], "page zero body")
    await _add_page(chain["topic_id"], "page one body")
    update, query, _ = _mk_query(f"tree.topic.view:{chain['topic_id']}")
    await tree_topic_view_callback(update, _mk_ctx())
    text = query.edit_message_text.await_args.kwargs["text"]
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "[Page 1]" in text
    assert "page zero body" in text
    assert "legacy body (must not render)" not in text
    assert "tree.page.next" in markup
    assert "tree.page.prev" not in markup


async def test_next_prev_navigation_boundaries():
    from src.handlers.content_tree import tree_page_next_callback, tree_page_prev_callback
    chain = await _make_published_topic()
    p0 = await _add_page(chain["topic_id"], "zero")
    p1 = await _add_page(chain["topic_id"], "one")
    p2 = await _add_page(chain["topic_id"], "two")

    update, query, _ = _mk_query(f"tree.page.next:{chain['topic_id']}:{p0.id}")
    await tree_page_next_callback(update, _mk_ctx())
    text = query.edit_message_text.await_args.kwargs["text"]
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "[Page 2]" in text and "one" in text
    assert "tree.page.prev" in markup and "tree.page.next" in markup

    update, query, _ = _mk_query(f"tree.page.next:{chain['topic_id']}:{p1.id}")
    await tree_page_next_callback(update, _mk_ctx())
    text = query.edit_message_text.await_args.kwargs["text"]
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "[Page 3]" in text
    assert "tree.page.next" not in markup, "next must be hidden on the last page"

    update, query, _ = _mk_query(f"tree.page.prev:{chain['topic_id']}:{p2.id}")
    await tree_page_prev_callback(update, _mk_ctx())
    text = query.edit_message_text.await_args.kwargs["text"]
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "[Page 2]" in text


async def test_inactive_pages_hidden_from_viewer():
    from src.handlers.content_tree import tree_topic_view_callback
    chain = await _make_published_topic()
    await _add_page(chain["topic_id"], "visible-a")
    await _add_page(chain["topic_id"], "hidden", is_active=False)
    await _add_page(chain["topic_id"], "visible-b")
    update, query, _ = _mk_query(f"tree.topic.view:{chain['topic_id']}")
    await tree_topic_view_callback(update, _mk_ctx())
    text = query.edit_message_text.await_args.kwargs["text"]
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "[Page 1]" in text
    assert "hidden" not in text
    assert "Pages (2)" in markup


async def test_pages_jump_menu_lists_pages():
    from src.handlers.content_tree import tree_page_menu_callback
    chain = await _make_published_topic()
    p0 = await _add_page(chain["topic_id"], "zero")
    p1 = await _add_page(chain["topic_id"], "one")
    ctx = _mk_ctx()
    ctx.user_data["tree_page_ctx"] = (chain["topic_id"], p1.id)
    update, query, _ = _mk_query(f"tree.page.menu:{chain['topic_id']}")
    await tree_page_menu_callback(update, ctx)
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"tree.page.view:{chain['topic_id']}:{p0.id}" in markup
    assert f"tree.page.view:{chain['topic_id']}:{p1.id}" in markup
    assert f"tree.page.view:{chain['topic_id']}:{p1.id}" in markup


async def test_page_refs_and_gallery_are_topic_shared():
    from src.handlers.content_tree import tree_topic_view_callback
    chain = await _make_published_topic()
    await _add_page(chain["topic_id"], "body")
    from src.services.content_tree_service import ContentTreeService
    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        await svc.add_reference(content_node_id=chain["topic_id"], title="Shared Ref")
    update, query, _ = _mk_query(f"tree.topic.view:{chain['topic_id']}")
    await tree_topic_view_callback(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"tree.refs:{chain['topic_id']}" in markup


# ══════════════════════════════════════════════════════════════════
# Admin-only direct edit controls on the viewer
# ══════════════════════════════════════════════════════════════════


async def test_admin_sees_edit_page_on_viewer_screen():
    from src.handlers.content_tree import (
        tree_page_next_callback,
        tree_topic_view_callback,
    )
    chain = await _make_published_topic()
    p0 = await _add_page(chain["topic_id"], "zero")
    p1 = await _add_page(chain["topic_id"], "one")

    update, query, _ = _mk_query(f"tree.topic.view:{chain['topic_id']}", user_id=1330250174)
    await tree_topic_view_callback(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"treeadmin.page.edit:{p0.id}" in markup, "current page shows Edit Page for admins"

    update, query, _ = _mk_query(f"tree.page.next:{chain['topic_id']}:{p0.id}", user_id=1330250174)
    await tree_page_next_callback(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"treeadmin.page.edit:{p1.id}" in markup, "navigating pages keeps Edit Page for the shown page"


async def test_user_does_not_see_edit_controls_on_viewer():
    from src.handlers.content_tree import tree_topic_view_callback
    chain = await _make_published_topic()
    p0 = await _add_page(chain["topic_id"], "zero")
    update, query, _ = _mk_query(f"tree.topic.view:{chain['topic_id']}")
    await tree_topic_view_callback(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"treeadmin.page.edit:{p0.id}" not in markup, "normal users see no Page edit controls"
    assert "tree.user.page_edit" not in markup


async def test_admin_sees_edit_topic_on_legacy_single_page_view():
    from src.handlers.content_tree import tree_topic_view_callback
    chain = await _make_published_topic(rich_text="legacy body")
    update, query, _ = _mk_query(f"tree.topic.view:{chain['topic_id']}", user_id=1330250174)
    await tree_topic_view_callback(update, _mk_ctx())
    text = query.edit_message_text.await_args.kwargs["text"]
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "legacy body" in text
    assert f"treeadmin.edit:{chain['topic_id']}" in markup, "admins edit a legacy single-page topic directly"

    update, query, _ = _mk_query(f"tree.topic.view:{chain['topic_id']}")
    await tree_topic_view_callback(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "treeadmin.edit" not in markup, "normal users see no Topic edit controls"


# ══════════════════════════════════════════════════════════════════
# Admin flow — pages management
# ══════════════════════════════════════════════════════════════════


async def test_admin_pages_screen_offers_seed_for_existing_text():
    from src.handlers.content_tree import tree_admin_pages_callback
    chain = await _make_published_topic(rich_text="existing topic text")
    update, query, _ = _mk_query(f"treeadmin.pages:{chain['topic_id']}")
    await tree_admin_pages_callback(update, _mk_ctx())
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"treeadmin.page.seed:{chain['topic_id']}" in markup
    assert f"treeadmin.page.add:{chain['topic_id']}" in markup


async def test_admin_seed_creates_first_page_with_topic_text():
    from src.handlers.content_tree import tree_admin_page_seed_callback
    chain = await _make_published_topic(rich_text="existing topic text")
    update, query, _ = _mk_query(f"treeadmin.page.seed:{chain['topic_id']}")
    await tree_admin_page_seed_callback(update, _mk_ctx())
    pages = await _get_pages(chain["topic_id"])
    assert len(pages) == 1
    assert pages[0].rich_text == "existing topic text"
    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "treeadmin.page" in markup and "treeadmin.page.seed" not in markup


async def test_admin_add_page_asks_for_text_then_creates():
    from src.handlers.content_tree import tree_admin_page_add_start, tree_pending_message
    from src.states.tree import TreePending
    chain = await _make_published_topic()
    update, query, _ = _mk_query(f"treeadmin.page.add:{chain['topic_id']}")
    ctx = _mk_ctx()
    await tree_admin_page_add_start(update, ctx)
    assert ctx.user_data["tree_pending"] == TreePending.ADD_PAGE_TEXT

    update = _mk_text_update("manual page text")
    await tree_pending_message(update, ctx)
    pages = await _get_pages(chain["topic_id"])
    assert len(pages) == 1
    assert "manual page text" in pages[0].rich_text


async def test_admin_edit_page_text():
    from src.handlers.content_tree import tree_admin_page_edit_start, tree_pending_message
    from src.states.tree import TreePending
    chain = await _make_published_topic()
    page = await _add_page(chain["topic_id"], "before")
    update, query, _ = _mk_query(f"treeadmin.page.edit:{page.id}")
    ctx = _mk_ctx()
    await tree_admin_page_edit_start(update, ctx)
    assert ctx.user_data["tree_pending"] == TreePending.EDIT_PAGE_TEXT
    assert ctx.user_data["tree_page_topic_id"] == chain["topic_id"]

    update = _mk_text_update("after")
    await tree_pending_message(update, ctx)
    pages = await _get_pages(chain["topic_id"])
    assert "after" in pages[0].rich_text


async def test_admin_toggle_page():
    from src.handlers.content_tree import tree_admin_page_toggle
    chain = await _make_published_topic()
    page = await _add_page(chain["topic_id"], "body")
    update, query, _ = _mk_query(f"treeadmin.page.toggle:{page.id}")
    await tree_admin_page_toggle(update, _mk_ctx())
    pages = await _get_pages(chain["topic_id"])
    assert pages[0].is_active is False


async def test_admin_delete_page_requires_matching_confirm():
    from src.handlers.content_tree import (
        tree_admin_page_delete,
        tree_admin_page_delete_confirm,
    )
    chain = await _make_published_topic()
    page = await _add_page(chain["topic_id"], "doomed")

    update, query, _ = _mk_query(f"treeadmin.page.del:{page.id}")
    ctx = _mk_ctx()
    await tree_admin_page_delete(update, ctx)
    assert ctx.user_data["tree_del_ctx"] == ("page", page.id)

    update, query, _ = _mk_query(f"treeadmin.page.del.confirm:{page.id}", user_id=1330250174)
    bad_ctx = _mk_ctx()
    bad_ctx.user_data["tree_del_ctx"] = ("node", 12345)
    await tree_admin_page_delete_confirm(update, bad_ctx)
    assert len(await _get_pages(chain["topic_id"])) == 1

    update, query, _ = _mk_query(f"treeadmin.page.del.confirm:{page.id}", user_id=1330250174)
    await tree_admin_page_delete_confirm(update, ctx)
    assert len(await _get_pages(chain["topic_id"])) == 0


# ══════════════════════════════════════════════════════════════════
# Publish-on-first-content (auto-publish once real content exists)
# ══════════════════════════════════════════════════════════════════


async def _make_draft_topic(title="Unpublished Topic"):
    from src.services.content_tree_service import ContentTreeService
    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        module_id = await _airway_module_id()
        section = await svc.create_section(module_id, name="Pub Section")
        subsection = await svc.create_subsection(module_id, parent_id=section.id, name="Pub Sub")
        topic = await svc.create_topic(module_id, parent_id=subsection.id, title=title)
        return {"topic_id": topic.id}


async def _topic_published(topic_id):
    from src.services.content_tree_service import ContentTreeService
    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        topic = await svc.get_topic(topic_id)
        return bool(topic and topic.is_published)


async def test_single_page_topic_auto_publishes_on_first_body():
    from src.handlers.content_tree import tree_pending_message
    from src.states.tree import TreePending
    chain = await _make_draft_topic()
    ctx = _mk_ctx()
    ctx.user_data["tree_draft_id"] = chain["topic_id"]
    ctx.user_data["tree_pending"] = TreePending.ADD_TOPIC_RICH_TEXT
    await tree_pending_message(_mk_text_update("real body"), ctx)
    assert await _topic_published(chain["topic_id"]) is True


async def test_single_page_topic_cancel_stays_draft():
    from src.handlers.content_tree import tree_pending_message
    from src.states.tree import TreePending
    chain = await _make_draft_topic()
    ctx = _mk_ctx()
    ctx.user_data["tree_draft_id"] = chain["topic_id"]
    ctx.user_data["tree_pending"] = TreePending.ADD_TOPIC_RICH_TEXT
    await tree_pending_message(_mk_text_update("/cancel"), ctx)
    assert await _topic_published(chain["topic_id"]) is False


async def test_multi_page_first_page_auto_publishes_topic():
    from src.handlers.content_tree import tree_pending_message
    from src.states.tree import TreePending
    chain = await _make_draft_topic()
    ctx = _mk_ctx()
    ctx.user_data["tree_target_id"] = chain["topic_id"]
    ctx.user_data["tree_pending"] = TreePending.ADD_PAGE_TEXT
    await tree_pending_message(_mk_text_update("page zero"), ctx)
    assert await _topic_published(chain["topic_id"]) is True
    assert len(await _get_pages(chain["topic_id"])) == 1


async def test_adding_page_to_explicitly_drafted_topic_keeps_draft():
    from src.handlers.content_tree import tree_pending_message
    from src.states.tree import TreePending
    from src.services.content_tree_service import ContentTreeService
    chain = await _make_draft_topic()
    async with _test_session_factory() as session:
        svc = ContentTreeService(session)
        await svc.update_topic(chain["topic_id"], rich_text="existing body")
    ctx = _mk_ctx()
    ctx.user_data["tree_target_id"] = chain["topic_id"]
    ctx.user_data["tree_pending"] = TreePending.ADD_PAGE_TEXT
    await tree_pending_message(_mk_text_update("an extra page"), ctx)
    assert await _topic_published(chain["topic_id"]) is False
    assert len(await _get_pages(chain["topic_id"])) == 1


# ══════════════════════════════════════════════════════════════════
# SWAP reorder (tree_page kind)
# ══════════════════════════════════════════════════════════════════


async def test_tree_page_reorder_engine():
    from src.handlers.admin import _load_order_items, _swap_order_items
    chain = await _make_published_topic()
    p0 = await _add_page(chain["topic_id"], "a")
    p1 = await _add_page(chain["topic_id"], "b")
    p2 = await _add_page(chain["topic_id"], "c")

    items = await _load_order_items("tree_page", chain["topic_id"])
    assert [label for _, label in items] == ["[Page 1]", "[Page 2]", "[Page 3]"]
    assert [pid for pid, _ in items] == [p0.id, p1.id, p2.id]

    await _swap_order_items("tree_page", p0.id, p2.id, chain["topic_id"])
    pages = await _get_pages(chain["topic_id"])
    assert [p.id for p in pages] == [p2.id, p1.id, p0.id]
    assert [p.display_order for p in pages] == [0, 1, 2]