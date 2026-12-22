"""Calculator cover-image flow tests.

Covers the change: when a calculator has a configured cover image on its
configuration row (``calculator_configs.cover_media_id``), opening it sends
the cover photo with the form text (warning/instruction) as an HTML caption
instead of a separate text message. Calculators without a cover keep the
previous text-only behavior.
"""

import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Set testing flag and project root BEFORE importing project modules
os.environ["TAKHEDROLOGY_TESTING"] = "1"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# ── File-backed test SQLite engine (patched before importing the app) ──
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_calc_cover_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test.db")

_test_engine = create_async_engine(
    f"sqlite+aiosqlite:///{_TEST_DB_PATH}",
    echo=False,
    future=True,
    poolclass=NullPool,
)
_test_session_factory = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)

import src.core.database.engine as _engine_mod

# Now import project modules
from src.core.database.base import Base
import src.models  # noqa: F401  (registers all models)
from src.core.database.seed import seed_all
from src.calculators.registry import get_calculator
from src.i18n import get_service, t
from src.i18n.keys import Keys
from src.models.calculator_config import CalculatorConfig
from src.models.media import Media

get_service()

from src.handlers.admin import (
    admin_calc_cover_preview,
    admin_calc_cover_receive,
    admin_calc_cover_remove,
    admin_calc_cover_set,
    admin_calc_view_callback,
)
from src.handlers.calculator import (
    _format_form_text,
    calc_edit_callback,
    calc_select_callback,
    calculator_entry,
)
from src.states.admin import AdminState

# One calculator config per slug, shared by all tests (covers are assigned
# per test via assign_cover). calculator_configs.calculator_slug is unique.
CALCULATOR_NAMES = {
    "bmi": "Body Mass Index (BMI)",
    "map": "Mean Arterial Pressure (MAP)",
    "ett": "ETT Size & Depth",
    "ibw": "Ideal Body Weight (IBW)",
    "acid_base_balance": "Acid-Base Balance",
    "pediatric_weight": "Pediatric Weight",
    "maintenance_fluid": "Maintenance Fluid",
}


# ── Model builders ─────────────────────────────────────────────────

def make_user(lang="en"):
    u = MagicMock()
    u.id = 12345
    u.username = "testuser"
    u.first_name = "Test"
    u.last_name = "User"
    u.language_code = lang
    return u


def make_message(user=None):
    msg = MagicMock()
    msg.text = "/start"
    msg.delete = AsyncMock()
    msg.chat = MagicMock()
    msg.chat.id = 999
    msg.from_user = user or make_user()
    return msg


def make_callback_query(data="test", user=None, message=None):
    q = MagicMock()
    q.data = data
    q.from_user = user or make_user()
    q.answer = AsyncMock()
    q.edit_message_text = AsyncMock()
    q.message = message or make_message()
    return q


def make_update(callback_query=None, user=None):
    u = MagicMock()
    u.callback_query = callback_query
    u.effective_user = user or make_user()
    return u


def make_context(user_data=None):
    ctx = MagicMock()
    ctx.user_data = user_data or {}
    ctx.bot = MagicMock()
    ctx.bot.send_photo = AsyncMock()
    ctx.bot.send_message = AsyncMock()
    sent = MagicMock()
    sent.chat_id = 999
    sent.message_id = 77001
    ctx.bot.send_photo.return_value = sent
    ctx.bot.send_message.return_value = sent
    return ctx


# ── Database helpers ───────────────────────────────────────────────

async def _setup_db():
    async with _test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with _test_session_factory() as session:
        await seed_all(session)
        for slug, name in CALCULATOR_NAMES.items():
            session.add(CalculatorConfig(
                calculator_slug=slug,
                name=name,
                description=f"{name} description",
                enabled=True,
                display_order=10,
            ))
        await session.commit()


@pytest.fixture(scope="session", autouse=True)
def _session_db():
    original_engine = _engine_mod.engine
    original_factory = _engine_mod.async_session_factory
    _engine_mod.engine = _test_engine
    _engine_mod.async_session_factory = _test_session_factory
    try:
        asyncio.run(_setup_db())
        yield
    finally:
        asyncio.run(_test_engine.dispose())
        _engine_mod.engine = original_engine
        _engine_mod.async_session_factory = original_factory
        shutil.rmtree(_TEST_DB_DIR, ignore_errors=True)


async def create_media(file_id: str, title: str = "Cover") -> int:
    """Create an active media row (like an admin upload would), return its id."""
    async with _test_session_factory() as session:
        media = Media(
            media_type="image",
            storage_path="calculator/test-cover.png",
            file_id=file_id,
            title=title,
            is_active=True,
        )
        session.add(media)
        await session.commit()
        return media.id


async def assign_cover(slug: str, file_id: str) -> int:
    """Create a media row and point the calculator config at it."""
    media_id = await create_media(file_id, title=f"{slug} Cover")
    async with _test_session_factory() as session:
        cfg = (await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )).scalar_one()
        cfg.cover_media_id = media_id
        await session.commit()
        return media_id


async def expected_caption(slug: str, lang: str = "en") -> str:
    """The exact form text the handler must produce as the photo caption."""
    async with _test_session_factory() as session:
        cfg = (await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )).scalar_one()
        calc = get_calculator(slug)
        return _format_form_text(calc, cfg, {}, lang=lang)


# ── Tests ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_cover_bmi_caption_english():
    await assign_cover("bmi", "FAKE:file:bmi")

    q = make_callback_query(data="calc.select:bmi", user=make_user(lang="en"))
    ctx = make_context({"language_code": "en"})
    update = make_update(callback_query=q, user=make_user(lang="en"))

    state = await calc_select_callback(update, ctx)

    assert state == 1  # CalculatorState.SHOW_FORM
    ctx.bot.send_photo.assert_awaited_once()
    kwargs = ctx.bot.send_photo.call_args.kwargs
    assert kwargs["photo"] == "FAKE:file:bmi"
    assert kwargs["parse_mode"] == "HTML"
    assert kwargs["caption"] == await expected_caption("bmi", "en")
    assert "Body Mass Index (BMI)" in kwargs["caption"]
    assert "<b>" in kwargs["caption"]
    assert "<br/>" not in kwargs["caption"]
    assert kwargs["reply_markup"] is not None
    # The warning/instruction is only in the caption — no separate text message.
    assert q.edit_message_text.await_count == 0
    ctx.bot.send_message.assert_not_awaited()
    # The source list message is replaced by the cover photo.
    q.message.delete.assert_awaited_once()
    assert ctx.user_data["calc_slug"] == "bmi"
    assert ctx.user_data["calc_form_message_id"] == 77001


@pytest.mark.asyncio
async def test_cover_map_and_ett():
    for slug in ("map", "ett"):
        await assign_cover(slug, f"FAKE:file:{slug}")

        q = make_callback_query(data=f"calc.select:{slug}", user=make_user(lang="en"))
        ctx = make_context({"language_code": "en"})
        update = make_update(callback_query=q, user=make_user(lang="en"))

        state = await calc_select_callback(update, ctx)

        assert state == 1
        ctx.bot.send_photo.assert_awaited_once()
        kwargs = ctx.bot.send_photo.call_args.kwargs
        assert kwargs["parse_mode"] == "HTML"
        assert kwargs["caption"] == await expected_caption(slug, "en")
        assert q.edit_message_text.await_count == 0


@pytest.mark.asyncio
async def test_cover_arabic_caption():
    await assign_cover("bmi", "FAKE:file:bmi:ar")

    q = make_callback_query(data="calc.select:bmi", user=make_user(lang="ar"))
    ctx = make_context({"language_code": "ar"})
    update = make_update(callback_query=q, user=make_user(lang="ar"))

    state = await calc_select_callback(update, ctx)

    assert state == 1
    kwargs = ctx.bot.send_photo.call_args.kwargs
    assert kwargs["parse_mode"] == "HTML"
    caption = kwargs["caption"]
    assert caption == await expected_caption("bmi", "ar")
    ar_weight = t("calc.input.weight", lang="ar")
    ar_height = t("calc.input.height", lang="ar")
    assert ar_weight != "Weight"
    assert ar_weight in caption
    assert ar_height in caption
    assert "<br/>" not in caption


@pytest.mark.asyncio
async def test_calculator_without_cover_falls_back_to_text():
    # ibw has no cover_media_id configured → the exact previous behavior.
    q = make_callback_query(data="calc.select:ibw", user=make_user(lang="en"))
    ctx = make_context({"language_code": "en"})
    update = make_update(callback_query=q, user=make_user(lang="en"))

    state = await calc_select_callback(update, ctx)

    assert state == 1
    q.edit_message_text.assert_awaited_once()
    kwargs = q.edit_message_text.call_args.kwargs
    assert kwargs["parse_mode"] == "HTML"
    assert kwargs["text"] == await expected_caption("ibw", "en")
    assert "Ideal Body Weight (IBW)" in kwargs["text"]
    assert kwargs["reply_markup"] is not None
    ctx.bot.send_photo.assert_not_awaited()
    q.message.delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_cover_send_failure_falls_back_to_text():
    await assign_cover("pediatric_weight", "FAKE:file:pw")

    q = make_callback_query(data="calc.select:pediatric_weight", user=make_user(lang="en"))
    ctx = make_context({"language_code": "en"})
    ctx.bot.send_photo.side_effect = Exception("telegram down")
    update = make_update(callback_query=q, user=make_user(lang="en"))

    state = await calc_select_callback(update, ctx)

    assert state == 1
    q.edit_message_text.assert_awaited_once()
    kwargs = q.edit_message_text.call_args.kwargs
    assert "Pediatric Weight" in kwargs["text"]


@pytest.mark.asyncio
async def test_next_input_prompt_still_works_after_cover():
    await assign_cover("maintenance_fluid", "FAKE:file:mf")

    q = make_callback_query(data="calc.select:maintenance_fluid", user=make_user(lang="en"))
    ctx = make_context({"language_code": "en"})
    update = make_update(callback_query=q, user=make_user(lang="en"))

    select_state = await calc_select_callback(update, ctx)
    assert select_state == 1
    ctx.bot.send_photo.assert_awaited_once()

    # User taps the Weight field → prompt edits the same (photo) message.
    q2 = make_callback_query(data="calc.edit:maintenance_fluid:weight", user=make_user(lang="en"))
    update2 = make_update(callback_query=q2, user=make_user(lang="en"))

    next_state = await calc_edit_callback(update2, ctx)

    assert next_state == 2  # CalculatorState.AWAIT_INPUT
    q2.edit_message_text.assert_awaited_once()
    prompt = q2.edit_message_text.call_args.kwargs["text"]
    assert "Enter" in prompt
    assert "Weight" in prompt
    # No duplicate image or separate warning/instruction message.
    ctx.bot.send_photo.assert_awaited_once()
    ctx.bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_calc_entry_list_uses_text_as_before():
    """The calculator LIST itself is untouched (still a text message)."""
    q = make_callback_query(data="module:calculators", user=make_user(lang="en"))
    ctx = make_context({"language_code": "en"})
    update = make_update(callback_query=q, user=make_user(lang="en"))

    state = await calculator_entry(update, ctx)

    assert state == 0  # CalculatorState.LIST
    ctx.bot.send_photo.assert_not_awaited()
    q.edit_message_text.assert_awaited_once()


# ── Admin-managed covers ───────────────────────────────────────────

def _keyboard_data(reply_markup):
    if reply_markup is None:
        return []
    return [btn.callback_data for row in reply_markup.inline_keyboard for btn in row]


def make_photo_update(photo_file_id="FAKE:photo", user=None):
    photo = MagicMock()
    photo.file_id = photo_file_id
    photo.file_unique_id = "uniq_abc123"
    photo.file_size = 5000
    msg = MagicMock()
    msg.photo = [photo]
    msg.chat = MagicMock()
    msg.chat.id = 999
    msg.from_user = user or make_user()
    msg.reply_text = AsyncMock()
    u = MagicMock()
    u.message = msg
    u.effective_user = msg.from_user
    u.callback_query = None
    return u


async def admin_render_view(slug: str, update, ctx) -> int:
    q = make_callback_query(data=f"admin.calc.view:{slug}", user=update.callback_query and update.callback_query.from_user)
    up = make_update(callback_query=q)
    return await admin_calc_view_callback(up, ctx)


@pytest.mark.asyncio
async def test_admin_calc_view_shows_cover_status_none():
    q = make_callback_query(data="admin.calc.view:ibw", user=make_user(lang="en"))
    ctx = make_context({"language_code": "en"})
    update = make_update(callback_query=q, user=make_user(lang="en"))

    state = await admin_calc_view_callback(update, ctx)

    assert state == AdminState.CALC_LIST
    text = q.edit_message_text.call_args.kwargs["text"]
    assert t(Keys.CALC_ADMIN_COVER_NONE, lang="en") in text
    data = _keyboard_data(q.edit_message_text.call_args.kwargs["reply_markup"])
    # No cover → no preview/remove buttons, but the set button exists.
    assert not any(d.startswith("admin.calc.coverprev:") for d in data)
    assert not any(d.startswith("admin.calc.coverrm:") for d in data)
    assert any(d == "admin.calc.cover:ibw" for d in data)


@pytest.mark.asyncio
async def test_admin_calc_view_shows_cover_link_and_buttons():
    await assign_cover("ibw", "FAKE:file:ibw:admin")

    q = make_callback_query(data="admin.calc.view:ibw", user=make_user(lang="en"))
    ctx = make_context({"language_code": "en"})
    update = make_update(callback_query=q, user=make_user(lang="en"))

    state = await admin_calc_view_callback(update, ctx)

    assert state == AdminState.CALC_LIST
    text = q.edit_message_text.call_args.kwargs["text"]
    assert t(Keys.CALC_ADMIN_COVER_NONE, lang="en") not in text
    assert "ibw Cover" in text
    data = _keyboard_data(q.edit_message_text.call_args.kwargs["reply_markup"])
    assert any(d.startswith("admin.calc.coverprev:ibw") for d in data)
    assert any(d == "admin.calc.coverrm:ibw" for d in data)


@pytest.mark.asyncio
async def test_admin_calc_cover_set_prompts_photo():
    q = make_callback_query(data="admin.calc.cover:ett", user=make_user(lang="en"))
    ctx = make_context({"language_code": "en"})
    update = make_update(callback_query=q, user=make_user(lang="en"))

    state = await admin_calc_cover_set(update, ctx)

    assert state == AdminState.CALC_COVER_UPLOAD
    assert ctx.user_data["calc_cover_slug"] == "ett"
    text = q.edit_message_text.call_args.kwargs["text"]
    assert "cover for 'ETT Size & Depth'" in text


@pytest.mark.asyncio
async def test_admin_calc_cover_receive_saves_media_and_renders_view():
    media_id = await create_media("FAKE:file:upload:ett", title="ett Cover")
    ctx = make_context({"calc_cover_slug": "ett", "language_code": "en"})
    update = make_photo_update(photo_file_id="FAKE:file:upload:ett")

    with patch(
        "src.services.media_service.MediaService.download_from_telegram",
        new_callable=AsyncMock,
    ) as mock_dl:
        mock_dl.return_value = media_id
        state = await admin_calc_cover_receive(update, ctx)

    assert state == AdminState.CALC_LIST
    mock_dl.assert_awaited_once()

    async with _test_session_factory() as session:
        cfg = (await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == "ett")
        )).scalar_one()
        assert cfg.cover_media_id == media_id

    reply = update.message.reply_text.call_args
    text = reply.kwargs["text"]
    assert "ett Cover" in text
    data = _keyboard_data(reply.kwargs["reply_markup"])
    assert any(d.startswith("admin.calc.coverprev:ett") for d in data)


@pytest.mark.asyncio
async def test_admin_calc_cover_remove_clears_and_rerenders():
    await assign_cover("ett", "FAKE:file:rm:ett")

    q = make_callback_query(data="admin.calc.coverrm:ett", user=make_user(lang="en"))
    ctx = make_context({"language_code": "en"})
    update = make_update(callback_query=q, user=make_user(lang="en"))

    state = await admin_calc_cover_remove(update, ctx)

    assert state == AdminState.CALC_LIST
    async with _test_session_factory() as session:
        cfg = (await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == "ett")
        )).scalar_one()
        assert cfg.cover_media_id is None
    text = q.edit_message_text.call_args.kwargs["text"]
    assert t(Keys.CALC_ADMIN_COVER_NONE, lang="en") in text


@pytest.mark.asyncio
async def test_admin_calc_cover_preview_sends_photo():
    file_id = "FAKE:file:preview:map"
    await assign_cover("map", file_id)

    q = make_callback_query(data="admin.calc.coverprev:map", user=make_user(lang="en"))
    ctx = make_context({"language_code": "en"})
    update = make_update(callback_query=q, user=make_user(lang="en"))

    state = await admin_calc_cover_preview(update, ctx)

    assert state == AdminState.CALC_LIST
    ctx.bot.send_photo.assert_awaited_once()
    assert ctx.bot.send_photo.call_args.kwargs["photo"] == file_id


@pytest.mark.asyncio
async def test_admin_saved_cover_used_by_user_flow():
    file_id = "FAKE:file:admin:ibw"
    media_id = await create_media(file_id, title="ibw Cover")

    ctx = make_context({"calc_cover_slug": "ibw", "language_code": "en"})
    update = make_photo_update(photo_file_id=file_id)
    with patch(
        "src.services.media_service.MediaService.download_from_telegram",
        new_callable=AsyncMock,
    ) as mock_dl:
        mock_dl.return_value = media_id
        await admin_calc_cover_receive(update, ctx)

    # User opens the calculator → the admin-saved cover is used as photo.
    q = make_callback_query(data="calc.select:ibw", user=make_user(lang="en"))
    ctx2 = make_context({"language_code": "en"})
    update2 = make_update(callback_query=q, user=make_user(lang="en"))

    state = await calc_select_callback(update2, ctx2)

    assert state == 1
    ctx2.bot.send_photo.assert_awaited_once()
    kwargs = ctx2.bot.send_photo.call_args.kwargs
    assert kwargs["photo"] == file_id
    assert kwargs["caption"] == await expected_caption("ibw", "en")