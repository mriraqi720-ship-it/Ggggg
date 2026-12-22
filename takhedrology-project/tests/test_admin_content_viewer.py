"""Tests for the READ-ONLY calculator content viewer in the admin panel."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.core.database.base import Base
from src.services.calculator_content_seed import seed_calculator_content

ALL_SLUGS = [
    "bmi", "map", "ett", "ibw", "acid_base_balance",
    "pediatric_weight", "maintenance_fluid", "fluid_deficit",
    "blood_loss_replacement",
]


@pytest.fixture
async def mem_factory(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    monkeypatch.setattr(
        "src.core.database.engine.async_session_factory", factory,
    )
    yield factory
    await engine.dispose()


def _cb_update(data: str):
    update = MagicMock()
    query = MagicMock()
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.from_user = MagicMock()
    query.data = data
    update.callback_query = query
    return update


def _ctx(lang: str = "en"):
    context = MagicMock()
    context.user_data = {"language_code": lang}
    return context


def _captured(update):
    kwargs = update.callback_query.edit_message_text.call_args.kwargs
    return kwargs["text"], kwargs["reply_markup"]


def _callback_datas(update) -> list[str]:
    _, markup = _captured(update)
    return [
        btn.callback_data
        for row in markup.inline_keyboard
        for btn in row
    ]


# ────────────────────────────────────────────────────────────────
# Service raw fetch (no fallbacks — actual stored rows)
# ────────────────────────────────────────────────────────────────


class TestFetchRows:
    async def test_returns_actual_rows_including_invisible(self, mem_factory):
        from src.models.calculator_content import CalculatorContent
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        async with mem_factory() as session:
            session.add(CalculatorContent(
                calculator_slug="bmi", lang="en", section_key="extra",
                title="Hidden", position=99, visible=False,
            ))
            await session.commit()

        rows = await content_service.fetch_rows("bmi", "en")
        assert set(rows) >= {
            "title", "label", "case_data", "results",
            "assessment", "references", "extra",
        }
        assert rows["extra"].visible is False

    async def test_no_cross_slug_or_lang_leakage(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        rows_en = await content_service.fetch_rows("map", "en")
        rows_ar = await content_service.fetch_rows("map", "ar")
        assert rows_en and rows_ar
        assert rows_en["case_data"] is not rows_ar["case_data"]
        assert rows_en["title"].lang == "en"
        assert rows_ar["title"].lang == "ar"

    async def test_empty_table_yields_no_rows(self, mem_factory):
        from src.services.calculator_content_service import content_service

        rows = await content_service.fetch_rows("bmi", "en")
        assert rows == {}


# ────────────────────────────────────────────────────────────────
# Viewer screens
# ────────────────────────────────────────────────────────────────


class TestViewerScreens:
    async def test_calculator_list_displayed(self, mem_factory):
        from src.handlers.admin import (
            AdminState,
            admin_calc_content_list_callback,
        )

        update = _cb_update("admin.calccontent")
        result = await admin_calc_content_list_callback(update, _ctx())
        text, _ = _captured(update)

        assert result == AdminState.CALC_CONTENT_LIST
        assert "read-only" in text
        datas = _callback_datas(update)
        for slug in ALL_SLUGS:
            assert f"admin.calccontent.calc:{slug}" in datas

    async def test_calculator_selection_works(self, mem_factory):
        from src.handlers.admin import (
            AdminState,
            admin_calc_content_lang_callback,
        )

        update = _cb_update("admin.calccontent.calc:bmi")
        result = await admin_calc_content_lang_callback(update, _ctx())
        text, _ = _captured(update)

        assert result == AdminState.CALC_CONTENT_LANG
        assert "BMI" in text
        datas = _callback_datas(update)
        assert "admin.calccontent.lang:bmi:en" in datas
        assert "admin.calccontent.lang:bmi:ar" in datas

    async def test_unknown_slug_falls_back_to_list(self, mem_factory):
        from src.handlers.admin import (
            AdminState,
            admin_calc_content_lang_callback,
        )

        update = _cb_update("admin.calccontent.calc:nope")
        result = await admin_calc_content_lang_callback(update, _ctx())
        assert result == AdminState.CALC_CONTENT_LIST

    async def test_english_viewer_works(self, mem_factory):
        from src.handlers.admin import (
            AdminState,
            admin_calc_content_view_callback,
        )

        await seed_calculator_content(session_factory=mem_factory)
        update = _cb_update("admin.calccontent.lang:bmi:en")
        result = await admin_calc_content_view_callback(update, _ctx())
        text, _ = _captured(update)

        assert result == AdminState.CALC_CONTENT_VIEW
        assert "Language:" in text
        assert "Read-only" in text
        assert "[case_data]" in text and "[results]" in text
        assert "[assessment]" in text and "[references]" in text
        assert "Result label (label):" in text

    async def test_arabic_viewer_works(self, mem_factory):
        from src.handlers.admin import admin_calc_content_view_callback

        await seed_calculator_content(session_factory=mem_factory)
        update = _cb_update("admin.calccontent.lang:pediatric_weight:ar")
        await admin_calc_content_view_callback(update, _ctx())
        text, _ = _captured(update)

        assert "بيانات الحالة" in text
        assert "[case_data]" in text

    async def test_sections_displayed_in_position_order(self, mem_factory):
        from src.handlers.admin import admin_calc_content_view_callback

        await seed_calculator_content(session_factory=mem_factory)
        update = _cb_update("admin.calccontent.lang:bmi:en")
        await admin_calc_content_view_callback(update, _ctx())
        text, _ = _captured(update)

        order = ["[case_data]", "[results]", "[assessment]", "[references]"]
        indexes = [text.index(marker) for marker in order]
        assert indexes == sorted(indexes)


# ────────────────────────────────────────────────────────────────
# Missing-row handling
# ────────────────────────────────────────────────────────────────


class TestMissingRows:
    async def test_empty_table_reports_all_missing(self, mem_factory):
        from src.handlers.admin import admin_calc_content_view_callback

        update = _cb_update("admin.calccontent.lang:bmi:en")
        await admin_calc_content_view_callback(update, _ctx())
        text, _ = _captured(update)

        assert text.count("missing") >= 6
        assert "[case_data] — missing" in text
        assert "[label] — missing" in text

    async def test_partially_missing_row_is_flagged(self, mem_factory):
        from sqlalchemy import delete

        from src.handlers.admin import admin_calc_content_view_callback
        from src.models.calculator_content import CalculatorContent

        await seed_calculator_content(session_factory=mem_factory)
        async with mem_factory() as session:
            await session.execute(
                delete(CalculatorContent).where(
                    CalculatorContent.calculator_slug == "bmi",
                    CalculatorContent.lang == "en",
                    CalculatorContent.section_key == "references",
                )
            )
            await session.commit()

        update = _cb_update("admin.calccontent.lang:bmi:en")
        await admin_calc_content_view_callback(update, _ctx())
        text, _ = _captured(update)

        assert "[references] — missing" in text
        assert "[case_data]  pos=" in text  # remaining sections still shown


# ────────────────────────────────────────────────────────────────
# Navigation & read-only guarantees
# ────────────────────────────────────────────────────────────────


class TestNavigationAndReadOnly:
    async def test_back_navigation_targets(self, mem_factory):
        from src.handlers.admin import (
            admin_calc_content_lang_callback,
            admin_calc_content_list_callback,
            admin_calc_content_view_callback,
        )

        await seed_calculator_content(session_factory=mem_factory)

        list_update = _cb_update("admin.calccontent")
        await admin_calc_content_list_callback(list_update, _ctx())
        list_datas = _callback_datas(list_update)
        assert "admin.calculators" in list_datas
        assert "admin" in list_datas

        lang_update = _cb_update("admin.calccontent.calc:bmi")
        await admin_calc_content_lang_callback(lang_update, _ctx())
        lang_datas = _callback_datas(lang_update)
        assert "admin.calccontent" in lang_datas
        assert "admin" in lang_datas

        view_update = _cb_update("admin.calccontent.lang:bmi:en")
        await admin_calc_content_view_callback(view_update, _ctx())
        view_datas = _callback_datas(view_update)
        assert view_datas == [
            "admin.calccontent.edit:bmi:en",
            "admin.calccontent.struct:bmi:en",
            "admin.calccontent",
            "admin",
        ]

    async def test_screens_expose_no_action_buttons(self, mem_factory):
        from src.handlers.admin import (
            admin_calc_content_lang_callback,
            admin_calc_content_list_callback,
            admin_calc_content_view_callback,
        )

        forbidden = ("edit", "save", "del", "toggle", "order", ".add")

        list_update = _cb_update("admin.calccontent")
        await admin_calc_content_list_callback(list_update, _ctx())
        for data in _callback_datas(list_update):
            assert not any(word in data for word in forbidden), data

        lang_update = _cb_update("admin.calccontent.calc:bmi")
        await admin_calc_content_lang_callback(lang_update, _ctx())
        for data in _callback_datas(lang_update):
            assert not any(word in data for word in forbidden), data

        view_update = _cb_update("admin.calccontent.lang:bmi:en")
        await admin_calc_content_view_callback(view_update, _ctx())
        for data in _callback_datas(view_update):
            assert not any(word in data for word in forbidden), data

    async def test_invalid_view_lang_defaults_to_english(self, mem_factory):
        from src.handlers.admin import (
            AdminState,
            admin_calc_content_view_callback,
        )

        await seed_calculator_content(session_factory=mem_factory)
        update = _cb_update("admin.calccontent.lang:bmi:fr")
        result = await admin_calc_content_view_callback(update, _ctx())
        text, _ = _captured(update)

        assert result == AdminState.CALC_CONTENT_VIEW
        assert "Language:" in text


class TestAdminFlowsUnaffected:
    async def test_calculators_screen_gains_viewer_entry_keeps_actions(
        self, mem_factory,
    ):
        from src.handlers.admin import (
            AdminState,
            admin_calculators_callback,
        )
        from src.models.calculator_config import CalculatorConfig

        async with mem_factory() as session:
            session.add(CalculatorConfig(
                calculator_slug="bmi", name="BMI", description="d",
                result_label="BMI", result_unit="kg/m²",
                enabled=True, display_order=10,
            ))
            await session.commit()

        update = _cb_update("admin.calculators")
        result = await admin_calculators_callback(update, _ctx())

        assert result == AdminState.CALC_LIST
        datas = _callback_datas(update)
        assert "admin.calc.add" in datas
        assert "admin.back" in datas
        assert "admin.calc.view:bmi" in datas
        assert "admin.calccontent" in datas

    def test_admin_conversation_handler_still_builds(self):
        from src.handlers.admin import build_admin_conversation_handler
        from src.states.admin import AdminState as States

        handler = build_admin_conversation_handler()
        assert handler is not None
        assert int(States.CALC_CONTENT_VIEW) == 32
