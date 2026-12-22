"""Focused tests for the redesigned 6-area Admin Panel.

Covers the new navigation (CONTENT / MEDICAL CALCULATORS / TESTS / GALLERY /
USERS / SEARCH), the SWAP reorder engine for every reorder kind, the users
area, and the editor media SWAP reorder.

Tests run on an in-memory/temp SQLite engine with ``Base.metadata.create_all``
(the ``topics.display_order`` column is created from the updated model metadata).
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

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_admin_panel_")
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
            admin = await svc.get_or_create_user(
                telegram_id=1330250174, username="testadmin", first_name="Admin", last_name="Test"
            )
            assert admin is not None
        # Seed a couple of calculator configs for the SWAP tests
        from src.models.calculator_config import CalculatorConfig
        async with _test_session_factory() as session:
            cfg1 = CalculatorConfig(calculator_slug="crash", name="Crash Cart", enabled=True, display_order=0)
            cfg2 = CalculatorConfig(calculator_slug="dose", name="Dose Calc", enabled=True, display_order=1)
            cfg3 = CalculatorConfig(calculator_slug="fluid", name="Fluid Calc", enabled=True, display_order=2)
            session.add_all([cfg1, cfg2, cfg3])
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


def _mk_query(data, user_id=1):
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


async def _drugs_module_id():
    from src.services.admin_service import AdminService
    async with _Ctx(AdminService) as service:
        mod = await service.get_module_by_slug("drugs")
        assert mod is not None, "drugs module must be seeded"
        return mod.id


async def _create_topic(module_id, title, created_by=1):
    from src.services.topic_service import TopicService
    async with _Ctx(TopicService) as service:
        return await service.create_topic(
            module_id=module_id,
            title=title,
            description=None,
            status_name="draft",
            created_by=created_by,
        )


# ══════════════════════════════════════════════════════════════════
# 1. Main menu — six areas
# ══════════════════════════════════════════════════════════════════
async def test_main_menu_has_six_areas():
    from src.keyboards.admin import get_admin_main_keyboard

    kb = get_admin_main_keyboard(lang="en")
    markup = kb.to_json()
    for area in ("content", "calculators", "tests", "gallery", "users", "search"):
        assert f"admin.area:{area}" in markup, f"main menu missing area {area}"
    print("  [Admin Panel] Main menu has 6 areas: PASS")


# ══════════════════════════════════════════════════════════════════
# 2. Area navigation renders each submenu
# ══════════════════════════════════════════════════════════════════
async def test_area_navigation_renders_submenus():
    from src.handlers.admin import admin_area_callback

    # CONTENT submenu has the section list
    update, query, _ = _mk_query("admin.area:content")
    await admin_area_callback(update, _mk_ctx())
    kwargs = query.edit_message_text.await_args.kwargs
    markup = kwargs["reply_markup"].to_json()
    for sec in ("drugs", "airway", "equipment", "protocols", "mcqs"):
        assert f"admin.section:{sec}" in markup, f"content submenu missing {sec}"

    # TESTS submenu
    update, query, _ = _mk_query("admin.area:tests")
    await admin_area_callback(update, _mk_ctx())
    assert "admin.tests.add" in query.edit_message_text.await_args.kwargs["reply_markup"].to_json()

    # GALLERY submenu
    update, query, _ = _mk_query("admin.area:gallery")
    await admin_area_callback(update, _mk_ctx())
    assert "admin.gallery.add" in query.edit_message_text.await_args.kwargs["reply_markup"].to_json()

    # USERS submenu
    update, query, _ = _mk_query("admin.area:users")
    await admin_area_callback(update, _mk_ctx())
    assert "admin.users.all" in query.edit_message_text.await_args.kwargs["reply_markup"].to_json()

    # SEARCH submenu offers the search prompt
    update, query, _ = _mk_query("admin.area:search")
    await admin_area_callback(update, _mk_ctx())
    assert "admin.area.search.go" in query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    print("  [Admin Panel] Area navigation renders each submenu: PASS")


# ══════════════════════════════════════════════════════════════════
# 3. CONTENT → Drugs → manage lists drug topics
# ══════════════════════════════════════════════════════════════════
async def test_drugs_manage_lists_topics():
    from src.handlers.admin import admin_drugs_manage_callback

    mod_id = await _drugs_module_id()
    await _create_topic(mod_id, "A Drug Topic")

    update, query, _ = _mk_query("admin.drugs.manage")
    await admin_drugs_manage_callback(update, _mk_ctx())
    kwargs = query.edit_message_text.await_args.kwargs
    assert "reply_markup" in kwargs
    markup = kwargs["reply_markup"].to_json()
    assert "admin.topic:" in markup, "drugs manage must list topic entries"
    print("  [Admin Panel] Drugs manage lists topics: PASS")


# ══════════════════════════════════════════════════════════════════
# 4. The reorder keyboard builds pick buttons for a kind
# ══════════════════════════════════════════════════════════════════
def test_reorder_keyboard_builds_pick_buttons():
    from src.keyboards.admin import get_admin_reorder_keyboard

    kb = get_admin_reorder_keyboard(
        [(1, "Alpha"), (2, "Beta")],
        "calc",
        "admin.back",
        lang="en",
    )
    markup = kb.to_json()
    assert "admin.reorder.pick:calc:1" in markup
    assert "admin.reorder.pick:calc:2" in markup
    assert "admin.back" in markup
    print("  [Admin Panel] Reorder keyboard builds pick buttons: PASS")


# ══════════════════════════════════════════════════════════════════
# 5. SWAP reorder engine — calculators
# ══════════════════════════════════════════════════════════════════
async def test_swap_reorders_calculators():
    from src.handlers.admin import _load_order_items, _swap_order_items

    order_before = [item[0] for item in await _load_order_items("calc", None)]
    assert order_before == ["crash", "dose", "fluid"], f"unexpected calc order {order_before}"

    await _swap_order_items("calc", "crash", "fluid", None)
    order_after = [item[0] for item in await _load_order_items("calc", None)]
    assert order_after == ["fluid", "dose", "crash"], f"swap must exchange positions, got {order_after}"
    print("  [Admin Panel] SWAP reorders calculators: PASS")


# ══════════════════════════════════════════════════════════════════
# 6. SWAP reorder engine — topics (drugs module) via display_order
# ══════════════════════════════════════════════════════════════════
async def test_swap_reorders_topics_by_module():
    from src.handlers.admin import _load_order_items, _swap_order_items

    mod_id = await _drugs_module_id()
    tids = []
    for i in range(3):
        t = await _create_topic(mod_id, f"Swap Topic {i}")
        tids.append(t.id)

    order_before = [item[0] for item in await _load_order_items("topic", mod_id)]
    # our three freshly created topics sit at the tail, in creation order
    assert [order_before.index(t) for t in tids] == sorted(order_before.index(t) for t in tids)

    await _swap_order_items("topic", tids[0], tids[2], mod_id)
    order_after = [item[0] for item in await _load_order_items("topic", mod_id)]
    assert order_after.index(tids[2]) < order_after.index(tids[0]), (
        f"topic swap must exchange positions, got {order_after}"
    )
    print("  [Admin Panel] SWAP reorders topics by module: PASS")


# ══════════════════════════════════════════════════════════════════
# 7. SWAP reorder engine — Airway sections and topics
# ══════════════════════════════════════════════════════════════════
async def test_swap_reorders_airway():
    from src.handlers.admin import _load_order_items, _swap_order_items
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    async with _Ctx(ContentTreeService) as service:
        s1 = await service.create_section(module_id, name="SwapSection A")
        s2 = await service.create_section(module_id, name="SwapSection B")
        t1 = await service.create_topic(module_id, parent_id=s1.id, title="SwapTopic 1")
        t2 = await service.create_topic(module_id, parent_id=s1.id, title="SwapTopic 2")

    sec_order = [item[0] for item in await _load_order_items("tree_node", 0, module_id)]
    assert sec_order[0] == s1.id and sec_order[1] == s2.id

    await _swap_order_items("tree_node", s1.id, s2.id, 0, module_id)
    sec_order_after = [item[0] for item in await _load_order_items("tree_node", 0, module_id)]
    assert sec_order_after[0] == s2.id and sec_order_after[1] == s1.id

    topic_order = [item[0] for item in await _load_order_items("tree_node", s1.id)]
    assert topic_order == [t1.id, t2.id]
    await _swap_order_items("tree_node", t1.id, t2.id, s1.id, module_id)
    topic_order_after = [item[0] for item in await _load_order_items("tree_node", s1.id)]
    assert topic_order_after == [t2.id, t1.id]
    print("  [Admin Panel] SWAP reorders Airway sections and topics: PASS")


# ══════════════════════════════════════════════════════════════════
# 8. Calculator reorder flow via handler (start → pick → swap)
# ══════════════════════════════════════════════════════════════════
async def test_calc_reorder_handler_flow():
    from src.handlers.admin import (
        _load_order_items,
        admin_calc_reorder_start_callback,
        admin_reorder_pick_callback,
    )

    # Start the flow → keyboard with pick buttons
    update, query, _ = _mk_query("admin.calc.reorder")
    context = _mk_ctx()
    await admin_calc_reorder_start_callback(update, context)
    start_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "admin.reorder.pick:calc:" in start_markup

    # Determine the current first and last entries (relative to this test)
    order = [item[0] for item in await _load_order_items("calc", None)]
    first, last = order[0], order[-1]
    labels = dict(await _load_order_items("calc", None))

    # Pick item A (first) → prompt for item B, A remembered
    update, query, _ = _mk_query(f"admin.reorder.pick:calc:{first}")
    await admin_reorder_pick_callback(update, context)
    assert context.user_data["admin_reorder"]["a_id"] == first
    prompt_text = query.edit_message_text.await_args.kwargs["text"]
    assert labels[first] in prompt_text

    # Pick item B (last) → swap performed and state cleared
    update, query, _ = _mk_query(f"admin.reorder.pick:calc:{last}")
    await admin_reorder_pick_callback(update, context)
    assert "admin_reorder" not in context.user_data
    order_after = [item[0] for item in await _load_order_items("calc", None)]
    assert order_after[0] == last and order_after[-1] == first, (
        f"calc swap must exchange first/last, got {order_after}"
    )
    print("  [Admin Panel] Calculator reorder handler flow: PASS")


# ══════════════════════════════════════════════════════════════════
# 8b. Airway topic reorder via handler flow (start → pick → swap)
# ══════════════════════════════════════════════════════════════════
async def test_airway_topic_reorder_handler_flow():
    """The Airway admin reorder toggle must change the displayed topic order.

    Drives the real handler flow (start -> pick A -> pick B) using the string
    callback ids the actual buttons emit, and asserts the topics returned by
    ``get_topics`` (used to render the admin and user topic lists) are swapped.
    """
    from src.handlers.admin import (
        _load_order_items,
        admin_reorder_start_callback,
        admin_reorder_pick_callback,
    )
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    section_id = await _airway_section()
    subsection_id = await _airway_subsection(section_id)
    async with _Ctx(ContentTreeService) as service:
        t1 = await service.create_topic(module_id, parent_id=subsection_id, title="OrderTopic A")
        t2 = await service.create_topic(module_id, parent_id=subsection_id, title="OrderTopic B")

    # Start the airway-topic reorder flow from the admin UI.
    update, query, _ = _mk_query(f"admin.reorder.start:tree_node:{subsection_id}")
    context = _mk_ctx()
    context.user_data["tree_module_id"] = module_id
    await admin_reorder_start_callback(update, context)
    start_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"admin.reorder.pick:tree_node:{t1.id}" in start_markup
    assert f"admin.reorder.pick:tree_node:{t2.id}" in start_markup

    order_before = [item[0] for item in await _load_order_items("tree_node", subsection_id)]
    assert order_before == [t1.id, t2.id]

    # Pick A, then B — string ids exactly as the button callbacks emit.
    update, query, _ = _mk_query(f"admin.reorder.pick:tree_node:{t1.id}")
    await admin_reorder_pick_callback(update, context)
    assert context.user_data["admin_reorder"]["a_id"] == str(t1.id)

    update, query, _ = _mk_query(f"admin.reorder.pick:tree_node:{t2.id}")
    await admin_reorder_pick_callback(update, context)
    assert "admin_reorder" not in context.user_data

    # The displayed topic list (get_topics orders by display_order) must change.
    topics = await _airway_topics(subsection_id)
    ids_after = [t.id for t in topics]
    assert ids_after == [t2.id, t1.id], (
        f"airway topic reorder must exchange positions, got {ids_after}"
    )
    print("  [Admin Panel] Airway topic reorder handler flow: PASS")


# ══════════════════════════════════════════════════════════════════
# 9. Users area — list all users and view one user's info
# ══════════════════════════════════════════════════════════════════
async def test_users_area_list_and_info():
    from src.handlers.admin import admin_users_all_callback, admin_userinfo_callback
    from src.repositories.user_repository import UserRepository

    async with _Ctx(UserRepository) as repo:
        user = await repo.get_by_telegram_id(1330250174)
        assert user is not None, "seeded admin user must exist"
        user_id = user.id

    update, query, _ = _mk_query("admin.users.all")
    await admin_users_all_callback(update, _mk_ctx())
    assert f"admin.userinfo:{user_id}" in query.edit_message_text.await_args.kwargs["reply_markup"].to_json()

    update, query, _ = _mk_query(f"admin.userinfo:{user_id}")
    await admin_userinfo_callback(update, _mk_ctx())
    text = query.edit_message_text.await_args.kwargs["text"]
    assert "1330250174" in text
    assert "1330250174" in text, "user info must include telegram id"
    assert "Role" in text, "user info must include role"
    print("  [Admin Panel] Users area lists and shows info: PASS")


# ══════════════════════════════════════════════════════════════════
# 10. Editor media SWAP reorder — MediaService.swap
# ══════════════════════════════════════════════════════════════════
async def test_media_swap_reorder_service():
    from src.core.database.engine import async_session_factory
    from src.models.media import Media
    from src.repositories.media_repository import MediaRepository
    from src.services.media_service import MediaService

    mod_id = await _drugs_module_id()
    topic = await _create_topic(mod_id, "Media Swap Topic")
    topic_id = topic.id

    async with async_session_factory() as session:
        media_svc = MediaService(MediaRepository(session))
        ids = []
        for i in range(3):
            m = Media(
                media_type="image",
                storage_path=f"swap/med_{i}.jpg",
                file_name=f"med_{i}.jpg",
                original_filename=f"med_{i}.jpg",
                title=f"med_{i}",
                uploaded_by=1,
            )
            session.add(m)
            await session.flush()
            ids.append(m.id)
        await session.commit()
        for i in reversed(ids):
            await media_svc.attach_to_topic(topic_id, i)
        await session.commit()

        links = await media_svc.get_topic_media(topic_id)
        # attach adds to the front, so this reflects reverse creation order
        initial = [lm["media"].id for lm in links]
        assert initial == list(reversed(ids))

        # swap first and last of the current order
        first, last = initial[0], initial[-1]
        assert await media_svc.swap(topic_id, first, last) is True
        await session.commit()
        links_after = await media_svc.get_topic_media(topic_id)
        ids_after = [lm["media"].id for lm in links_after]
        assert ids_after[0] == last and ids_after[-1] == first

        # same-item swap is a no-op
        assert await media_svc.swap(topic_id, ids[0], ids[0]) is False
    print("  [Admin Panel] Editor media SWAP service: PASS")


# ══════════════════════════════════════════════════════════════════
# 11. Editor media reorder handler renders the pick flow
# ══════════════════════════════════════════════════════════════════
async def test_editor_media_reorder_handler():
    from src.core.database.engine import async_session_factory
    from src.handlers.editor import media_reorder_start
    from src.models.media import Media
    from src.repositories.media_repository import MediaRepository
    from src.services.media_service import MediaService

    mod_id = await _drugs_module_id()
    topic = await _create_topic(mod_id, "Media Handler Topic")
    topic_id = topic.id

    async with async_session_factory() as session:
        media_svc = MediaService(MediaRepository(session))
        m = Media(
            media_type="image",
            storage_path="swap/h.jpg",
            file_name="h.jpg",
            original_filename="h.jpg",
            title="h",
            uploaded_by=1,
        )
        session.add(m)
        await session.commit()
        await media_svc.attach_to_topic(topic_id, m.id)
        await session.commit()

    context = _mk_ctx()
    context.user_data["editor_topic_id"] = topic_id
    update, query, _ = _mk_query(f"editor.med.reorder:{topic_id}")
    await media_reorder_start(update, context)
    kwargs = query.edit_message_text.await_args.kwargs
    assert f"editor.med.pick:{topic_id}" in kwargs["reply_markup"].to_json()
    print("  [Admin Panel] Editor media reorder handler renders pick flow: PASS")


# ══════════════════════════════════════════════════════════════════
# 12. Routing-level regression: ConversationHandler handler selection
#
# These exercise the REAL build_admin_conversation_handler() + check_update,
# so they catch the "button click selects no handler" class of defect that
# direct-handler unit tests cannot see (e.g. an editor button whose callback
# pattern is not registered in the active ConversationHandler state).
# ══════════════════════════════════════════════════════════════════
def _route_callback(ch, state, data, raw=None):
    """Route a callback_data through check_update at a given admin state.

    Returns the selected handler's callback __name__ or None if no handler
    matches (which is what happens when a button silently does nothing).
    """
    from telegram import Update, User, Chat, CallbackQuery, Message

    user = User(id=1330250174, is_bot=False, first_name="T")
    chat = Chat(id=100, type="private")
    msg = Message(
        message_id=1, date=None, chat=chat, from_user=user,
        **({"text": raw} if raw is not None else {}),
    )
    if raw is not None:
        upd = Update(update_id=1, message=msg)
    else:
        cq = CallbackQuery(
            id="1", from_user=user, chat_instance="x", data=data, message=msg,
        )
        upd = Update(update_id=1, callback_query=cq)
    ch._conversations[ch._get_key(upd)] = state
    result = ch.check_update(upd)
    if result is None:
        return None
    state, key, handler, _ = result
    return handler.callback.__name__


async def test_routing_calc_detail_buttons_handled_in_calc_list():
    """Calc detail buttons (Toggle/Edit/Delete/Reorder) must route in CALC_LIST.

    The detail view (admin_calc_view_callback) returns AdminState.CALC_LIST, so
    those buttons must be registered in that state or they are silently dropped.
    """
    from src.handlers.admin import build_admin_conversation_handler
    ch = build_admin_conversation_handler()
    CALC_LIST = _admin_state("CALC_LIST")

    for data, expected in [
        ("admin.calc.toggle:crash", "admin_calc_toggle_callback"),
        ("admin.calc.edit:crash", "admin_calc_edit_callback"),
        ("admin.calc.del:crash", "admin_calc_delete_callback"),
        ("admin.calc.reorder", "admin_calc_reorder_start_callback"),
        ("admin.calc.view:crash", "admin_calc_view_callback"),
    ]:
        got = _route_callback(ch, CALC_LIST, data)
        assert got == expected, f"CALC_LIST {data!r} routed to {got!r}, expected {expected!r}"
    print("  [Admin Panel] Routing: calc detail buttons handled in CALC_LIST: PASS")


async def test_routing_calc_list_back_handled():
    """The calculator list Back button must route to admin_back in CALC_LIST.

    Previously it used 'admin.cat:system' which is not registered in CALC_LIST,
    so Back silently did nothing.
    """
    from src.handlers.admin import build_admin_conversation_handler
    ch = build_admin_conversation_handler()
    CALC_LIST = _admin_state("CALC_LIST")
    assert _route_callback(ch, CALC_LIST, "admin.back") == "admin_back_callback"
    assert _route_callback(ch, CALC_LIST, "admin.calculators") == "admin_calculators_callback"
    print("  [Admin Panel] Routing: calc list Back handled in CALC_LIST: PASS")


async def test_routing_main_text_routes_to_single_router():
    """A text message in MAIN_MENU must select the single admin_text_router.

    Before the fix, two identical MessageHandlers existed; the Users handler was
    always selected and silently swallowed the Search-area query.
    """
    from src.handlers.admin import build_admin_conversation_handler
    ch = build_admin_conversation_handler()
    MAIN_MENU = _admin_state("MAIN_MENU")
    got = _route_callback(ch, MAIN_MENU, None, raw="some search query")
    assert got == "admin_text_router", f"MAIN_MENU text routed to {got!r}"
    print("  [Admin Panel] Routing: MAIN_MENU text → single router: PASS")


async def test_routing_back_from_area_renders_area_screen():
    """Back button must be routed to admin_back in MAIN_MENU (all redesigned areas).

    And the redesigned area screen names must be resolvable by _render_screen so
    that navigation does not fall through to the main menu.
    """
    from src.handlers.admin import build_admin_conversation_handler, _render_screen
    ch = build_admin_conversation_handler()
    MAIN_MENU = _admin_state("MAIN_MENU")
    assert _route_callback(ch, MAIN_MENU, "admin.back") == "admin_back_callback"

    # _render_screen must render the redesigned screens, not fall through to the
    # main menu (the Bug #2 defect). Verify by the reply_markup each produces.
    # CONTENT area → sections keyboard with admin.section:
    context = _mk_ctx()
    context.user_data["admin_nav_stack"] = ["main"]
    update, query, _ = _mk_query("admin.back")
    await _render_screen(update, context, "area_content")
    content_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "admin.section:drugs" in content_markup, "back to CONTENT must render sections"

    # Drugs menu → drugs keyboard
    update, query, _ = _mk_query("admin.back")
    await _render_screen(update, context, "drugs_menu")
    drugs_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert "admin.drugs.add" in drugs_markup, "back to Drugs menu must render drugs keyboard"
    print("  [Admin Panel] Routing: Back + _render_screen resolves redesigned areas: PASS")


def _admin_state(name):
    from src.handlers.admin import AdminState
    return getattr(AdminState, name)


# ══════════════════════════════════════════════════════════════════
# 13. Content Tree CMS "Add Topic" — text entry handed off from the admin router
#
# Root cause being guarded: while the admin is in the Content Tree CMS, the admin
# ConversationHandler stays in MAIN_MENU, and its text MessageHandler
# (admin_text_router) is selected for the typed topic name. It must hand that
# text to tree_pending_message, otherwise the topic name is silently swallowed
# and no topic is created.
# ══════════════════════════════════════════════════════════════════
def _mk_airway_message(text):
    """Build a text-message update + context for Airway pending entry."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    message = SimpleNamespace(text=text)
    replies = []

    async def reply_text(*args, **kwargs):
        replies.append((args, kwargs))

    message.reply_text = reply_text
    user = SimpleNamespace(id=1330250174)
    update = SimpleNamespace(message=message, effective_user=user, callback_query=None)
    context = _mk_ctx()
    return update, context, replies


_AIRWAY_SEC_COUNTER = [0]


async def _airway_module_id():
    from src.services.admin_service import AdminService
    async with _Ctx(AdminService) as service:
        mod = await service.get_module_by_slug("airway")
        assert mod is not None, "airway module must be seeded"
        return mod.id


async def _airway_section():
    from src.services.content_tree_service import ContentTreeService
    _AIRWAY_SEC_COUNTER[0] += 1
    module_id = await _airway_module_id()
    async with _Ctx(ContentTreeService) as service:
        sec = await service.create_section(module_id, name=f"Regress Airway Section {_AIRWAY_SEC_COUNTER[0]}")
        return sec.id


_AIRWAY_SUB_COUNTER = [0]


async def _airway_subsection(section_id):
    from src.services.content_tree_service import ContentTreeService
    _AIRWAY_SUB_COUNTER[0] += 1
    module_id = await _airway_module_id()
    async with _Ctx(ContentTreeService) as service:
        sub = await service.create_subsection(
            module_id, section_id, name=f"Regress Airway Subsection {_AIRWAY_SUB_COUNTER[0]}"
        )
        return sub.id


async def _airway_topics(section_id):
    from src.services.content_tree_service import ContentTreeService
    async with _Ctx(ContentTreeService) as service:
        return await service.get_topics(section_id)


async def test_airway_add_topic_handed_off_from_admin_router():
    """The admin router must forward the typed topic name to the Airway flow.

    Reproduces: Airway Admin → Add Topic → Select Section → Enter Topic Name →
    topic created, linked to section, success reply produced.
    """
    from src.handlers.admin import admin_text_router
    from src.states.tree import TreePending

    module_id = await _airway_module_id()
    section_id = await _airway_section()
    subsection_id = await _airway_subsection(section_id)

    update, context, replies = _mk_airway_message("Bag-Mask Ventilation")
    context.user_data["tree_module_id"] = module_id
    context.user_data["tree_pending"] = int(TreePending.ADD_TOPIC_TITLE)
    context.user_data["tree_target_id"] = subsection_id

    result = await admin_text_router(update, context)

    assert result == _admin_state("MAIN_MENU")
    # topic created + linked to the selected subsection
    topics = await _airway_topics(subsection_id)
    assert len(topics) == 1, f"expected 1 topic, got {topics}"
    assert topics[0].title == "Bag-Mask Ventilation"
    assert topics[0].parent_id == subsection_id
    # a reply (success + rich-text prompt) was produced
    assert replies, "a success response must be sent"
    # state advanced to the rich-text step
    assert context.user_data["tree_pending"] == int(TreePending.ADD_TOPIC_RICH_TEXT)
    print("  [Airway] Add Topic via admin router → created + linked + replied: PASS")


async def test_airway_add_topic_empty_name_no_create():
    """An empty topic name is rejected without creating a topic."""
    from src.handlers.admin import admin_text_router
    from src.states.tree import TreePending

    module_id = await _airway_module_id()
    section_id = await _airway_section()
    subsection_id = await _airway_subsection(section_id)

    update, context, replies = _mk_airway_message("   ")
    context.user_data["tree_module_id"] = module_id
    context.user_data["tree_pending"] = int(TreePending.ADD_TOPIC_TITLE)
    context.user_data["tree_target_id"] = subsection_id

    result = await admin_text_router(update, context)
    assert result == _admin_state("MAIN_MENU")
    assert replies, "empty-name rejection message must be sent"
    # pending remains awaiting a title (unfinished)
    assert context.user_data["tree_pending"] == int(TreePending.ADD_TOPIC_TITLE)
    assert await _airway_topics(subsection_id) == []
    print("  [Airway] Add Topic empty name → rejected, no create: PASS")


async def test_airway_add_topic_missing_section_no_create():
    """With no stored container id the tree flow aborts cleanly (no crash,
    no orphan topic, pending cleared)."""
    from src.handlers.admin import admin_text_router
    from src.states.tree import TreePending

    module_id = await _airway_module_id()

    update, context, replies = _mk_airway_message("Orphan Topic")
    context.user_data["tree_module_id"] = module_id
    context.user_data["tree_pending"] = int(TreePending.ADD_TOPIC_TITLE)
    # deliberately no tree_target_id

    result = await admin_text_router(update, context)
    assert result == _admin_state("MAIN_MENU")
    # a clean error/abort reply is produced (no unhandled IntegrityError)
    assert replies, "a clean abort reply must be sent"
    # pending cleared so the admin is not left stuck
    assert "tree_pending" not in context.user_data
    print("  [Airway] Add Topic missing container id → clean abort, no crash: PASS")


async def test_airway_add_topic_cancel_aborts():
    """A cancel word aborts the Add Topic flow without creating a topic."""
    from src.handlers.admin import admin_text_router
    from src.states.tree import TreePending

    module_id = await _airway_module_id()
    section_id = await _airway_section()
    subsection_id = await _airway_subsection(section_id)

    update, context, _ = _mk_airway_message("/cancel")
    context.user_data["tree_module_id"] = module_id
    context.user_data["tree_pending"] = int(TreePending.ADD_TOPIC_TITLE)
    context.user_data["tree_target_id"] = subsection_id

    await admin_text_router(update, context)
    assert await _airway_topics(subsection_id) == []
    # pending cleared on abort
    assert "tree_pending" not in context.user_data
    print("  [Airway] Add Topic cancel → aborted, no create: PASS")


async def test_airway_subsection_selection_sets_state():
    """Selecting a subsection container stores tree_target_id and arms ADD_TOPIC_TITLE."""
    from src.handlers.content_tree import tree_admin_add_topic_start
    from src.states.tree import TreePending

    section_id = await _airway_section()
    subsection_id = await _airway_subsection(section_id)
    module_id = await _airway_module_id()

    update, _, _ = _mk_query(f"treeadmin.add.topic:{subsection_id}")
    context = _mk_ctx()
    context.user_data["tree_module_id"] = module_id
    await tree_admin_add_topic_start(update, context)

    assert context.user_data["tree_target_id"] == subsection_id
    assert context.user_data["tree_pending"] == int(TreePending.ADD_TOPIC_TITLE)
    print("  [Airway] Subsection selection stores target id + arms ADD_TOPIC_TITLE: PASS")


async def test_airway_strict_hierarchy_topic_rejected_under_section():
    """Strict Section → Subsection → Topic: a topic cannot be created directly
    under a section — the tree pending flow must reject it without creating."""
    from src.handlers.admin import admin_text_router
    from src.states.tree import TreePending

    module_id = await _airway_module_id()
    section_id = await _airway_section()

    update, context, replies = _mk_airway_message("Stray Topic")
    context.user_data["tree_module_id"] = module_id
    context.user_data["tree_pending"] = int(TreePending.ADD_TOPIC_TITLE)
    context.user_data["tree_target_id"] = section_id

    result = await admin_text_router(update, context)
    assert result == _admin_state("MAIN_MENU")
    # an error reply was sent and the flow was aborted cleanly
    assert replies, "a bad-parent rejection reply must be sent"
    assert "tree_pending" not in context.user_data
    # nothing was created under the section
    assert await _airway_topics(section_id) == []
    print("  [Airway] Strict hierarchy: topic under section → rejected: PASS")


async def test_airway_topic_parent_picker_lists_only_subsections():
    """The Add Topic parent picker lists subsections only (not sections)."""
    from src.handlers.content_tree import tree_admin_add_topic_start
    from src.states.tree import TreePending

    section_id = await _airway_section()
    subsection_id = await _airway_subsection(section_id)
    module_id = await _airway_module_id()

    update, query, _ = _mk_query("treeadmin.add.topic:0")
    context = _mk_ctx()
    context.user_data["tree_module_id"] = module_id
    await tree_admin_add_topic_start(update, context)

    markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"treeadmin.topic.pick:{subsection_id}" in markup, (
        "picker must offer the subsection as a topic parent"
    )
    assert f"treeadmin.topic.pick:{section_id}" not in markup, (
        "picker must NOT offer sections as topic parents"
    )
    print("  [Airway] Strict hierarchy: Add Topic picker lists subsections only: PASS")


async def test_airway_admin_children_add_buttons_follow_depth():
    """The admin children list mirrors the strict hierarchy: a section offers
    only \"Add Subsection\" and a subsection offers only \"Add Topic\"."""
    from src.handlers.content_tree import tree_admin_children_callback
    from src.services.content_tree_service import ContentTreeService

    module_id = await _airway_module_id()
    section_id = await _airway_section()
    subsection_id = await _airway_subsection(section_id)
    async with _Ctx(ContentTreeService) as service:
        await service.create_topic(module_id, parent_id=subsection_id, title="Deep Topic")

    # Section children (subsections) → only "Add Subsection"
    update, query, _ = _mk_query(f"treeadmin.sec.nodes:{section_id}")
    context = _mk_ctx()
    context.user_data["tree_module_id"] = module_id
    await tree_admin_children_callback(update, context)
    sec_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"treeadmin.add.sub:{section_id}" in sec_markup
    assert f"treeadmin.add.topic:" not in sec_markup

    # Subsection children (topics) → only "Add Topic"
    update, query, _ = _mk_query(f"treeadmin.sec.nodes:{subsection_id}")
    context = _mk_ctx()
    context.user_data["tree_module_id"] = module_id
    await tree_admin_children_callback(update, context)
    sub_markup = query.edit_message_text.await_args.kwargs["reply_markup"].to_json()
    assert f"treeadmin.add.topic:{subsection_id}" in sub_markup
    assert f"treeadmin.add.sub:" not in sub_markup
    print("  [Airway] Strict hierarchy: admin children add-buttons follow depth: PASS")
