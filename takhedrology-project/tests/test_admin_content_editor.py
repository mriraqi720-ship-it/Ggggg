"""Tests for the BASIC calculator content editor in the admin panel."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.core.database.base import Base
from src.services.calculator_content_seed import seed_calculator_content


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


def _msg_update(text: str):
    update = MagicMock()
    message = MagicMock()
    message.text = text
    message.reply_text = AsyncMock()
    update.message = message
    update.callback_query = None
    return update


def _ctx(lang: str = "en"):
    context = MagicMock()
    context.user_data = {"language_code": lang}
    return context


def _captured(update):
    kwargs = update.callback_query.edit_message_text.call_args.kwargs
    return kwargs["text"], kwargs["reply_markup"]


def _replied(update):
    kwargs = update.message.reply_text.call_args.kwargs
    return kwargs["text"], kwargs.get("reply_markup")


async def _snapshot(factory):
    from src.models.calculator_content import CalculatorContent

    async with factory() as session:
        res = await session.execute(select(CalculatorContent))
        return {
            (r.calculator_slug, r.lang, r.section_key): (
                r.title, r.content, r.position, r.visible, r.id,
            )
            for r in res.scalars()
        }


async def _get_row(factory, slug, lang, section_key):
    from src.models.calculator_content import CalculatorContent

    async with factory() as session:
        res = await session.execute(
            select(CalculatorContent).where(
                CalculatorContent.calculator_slug == slug,
                CalculatorContent.lang == lang,
                CalculatorContent.section_key == section_key,
            )
        )
        return res.scalar_one_or_none()


async def _delete_row(factory, slug, lang, section_key):
    from src.models.calculator_content import CalculatorContent

    async with factory() as session:
        res = await session.execute(
            select(CalculatorContent).where(
                CalculatorContent.calculator_slug == slug,
                CalculatorContent.lang == lang,
                CalculatorContent.section_key == section_key,
            )
        )
        row = res.scalar_one()
        await session.delete(row)
        await session.commit()


async def _open_editor(ctx, slug="bmi", lang="en", section="case_data"):
    """Drive select -> pick-section; returns (result, picker_update)."""
    from src.handlers.admin import (
        admin_calc_content_edit_section_callback,
        admin_calc_content_edit_select_callback,
    )

    r1 = await admin_calc_content_edit_select_callback(
        _cb_update(f"admin.calccontent.edit:{slug}:{lang}"), ctx,
    )
    picker = _cb_update(f"admin.calccontent.editsec:{slug}:{lang}:{section}")
    r2 = await admin_calc_content_edit_section_callback(picker, ctx)
    return r1, r2, picker


async def _submit_draft(ctx, text, slug="bmi", lang="en", section="case_data"):
    """Open the editor and submit replacement text -> (state, msg_update)."""
    from src.handlers.admin import admin_calc_content_edit_receive

    await _open_editor(ctx, slug=slug, lang=lang, section=section)
    msg = _msg_update(text)
    state = await admin_calc_content_edit_receive(msg, ctx)
    return state, msg


async def _draft_pending(ctx):
    """Return the live pending-edit dict (draft included)."""
    return ctx.user_data["admin_calccontent_edit"]


async def _press_save(ctx, slug="bmi", lang="en", section="case_data"):
    """Press Save on the preview screen -> (state, callback_update)."""
    from src.handlers.admin import admin_calc_content_preview_save_callback

    cb = _cb_update(f"admin.calccontent.save:{slug}:{lang}:{section}")
    state = await admin_calc_content_preview_save_callback(cb, ctx)
    return state, cb


# ────────────────────────────────────────────────────────────────
# Service: update_content validation + persistence
# ────────────────────────────────────────────────────────────────


class TestServiceUpdateContent:
    async def test_updates_english_standard_section(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        ok = await content_service.update_content(
            "bmi", "en", "case_data", "New case data body",
        )
        assert ok is True
        row = await _get_row(mem_factory, "bmi", "en", "case_data")
        assert row.content == "New case data body"

    async def test_updates_arabic_title_into_title_column(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        ok = await content_service.update_content("bmi", "ar", "title", "عنوان جديد")
        assert ok is True
        row = await _get_row(mem_factory, "bmi", "ar", "title")
        assert row.title == "عنوان جديد"
        assert not row.content

    async def test_en_and_ar_are_independent(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        en_before = (await _get_row(mem_factory, "map", "en", "results")).content
        ar_before = (await _get_row(mem_factory, "map", "ar", "results")).content

        await content_service.update_content("map", "ar", "results", "AR ONLY")
        assert (await _get_row(mem_factory, "map", "ar", "results")).content == "AR ONLY"
        assert (await _get_row(mem_factory, "map", "en", "results")).content == en_before

        await content_service.update_content("map", "en", "results", "EN ONLY")
        assert (await _get_row(mem_factory, "map", "en", "results")).content == "EN ONLY"
        assert (await _get_row(mem_factory, "map", "ar", "results")).content == "AR ONLY"
        assert en_before != "EN ONLY" and ar_before != "AR ONLY"

    async def test_only_the_selected_row_changes(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        await content_service.update_content("bmi", "en", "results", "CHANGED")
        after = await _snapshot(mem_factory)

        target = ("bmi", "en", "results")
        assert set(before) == set(after)
        diffs = [k for k in before if before[k] != after[k]]
        assert diffs == [target]
        old_t, _old_c, pos, vis, rid = before[target]
        new_t, _new_c, npos, nvis, nid = after[target]
        assert (pos, vis, rid) == (npos, nvis, nid)
        assert new_t == old_t

    async def test_identity_columns_preserved(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        row = await _get_row(mem_factory, "ett", "en", "assessment")
        created_at, row_id = row.created_at, row.id

        await content_service.update_content("ett", "en", "assessment", "Rewritten")

        fresh = await _get_row(mem_factory, "ett", "en", "assessment")
        assert fresh.created_at == created_at
        assert fresh.id == row_id
        assert fresh.position == row.position
        assert fresh.visible == row.visible
        assert fresh.updated_at is not None

    async def test_empty_text_rejected_and_row_untouched(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        for bad in ("", "   ", "\n\t "):
            with pytest.raises(ValueError, match="empty"):
                await content_service.update_content("bmi", "en", "label", bad)
        assert await _snapshot(mem_factory) == before

    async def test_missing_row_returns_false_and_creates_nothing(self, mem_factory):
        from src.models.calculator_content import CalculatorContent
        from src.services.calculator_content_service import content_service

        ok = await content_service.update_content("bmi", "en", "title", "x")
        assert ok is False
        async with mem_factory() as session:
            count = await session.execute(
                select(func.count()).select_from(CalculatorContent),
            )
            assert count.scalar_one() == 0

    async def test_static_validation_errors(self, mem_factory):
        from src.services.calculator_content_service import content_service

        with pytest.raises(ValueError, match="unknown_slug"):
            await content_service.update_content("nope", "en", "title", "x")
        with pytest.raises(ValueError, match="bad_lang"):
            await content_service.update_content("bmi", "fr", "title", "x")
        with pytest.raises(ValueError, match="bad_section"):
            await content_service.update_content("bmi", "en", "nope", "x")

    async def test_placeholders_stored_verbatim(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        literal = "Weight = {{estimated_weight}} kg\nResult: {{bmi_value}}"
        await content_service.update_content("bmi", "en", "results", literal)
        row = await _get_row(mem_factory, "bmi", "en", "results")
        assert row.content == literal


# ────────────────────────────────────────────────────────────────
# Handler flow: SELECT -> EDIT -> SAVE -> VIEW / CANCEL
# ────────────────────────────────────────────────────────────────


class TestEditorFlow:
    async def test_full_flow_saves_and_shows_updated_view(self, mem_factory):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        r1, r2, _picker = await _open_editor(ctx, section="case_data")
        assert r1 == AdminState.CALC_CONTENT_EDIT_SELECT
        assert r2 == AdminState.CALC_CONTENT_EDIT_INPUT
        assert ctx.user_data["admin_calccontent_edit"]["section"] == "case_data"

        state, _msg = await _submit_draft(ctx, "Freshly edited case data")
        assert state == AdminState.CALC_CONTENT_PREVIEW
        result, cb = await _press_save(ctx, section="case_data")
        assert result == AdminState.CALC_CONTENT_VIEW
        assert "admin_calccontent_edit" not in ctx.user_data

        text, markup = _captured(cb)
        assert "Saved." in text
        assert "Freshly edited case data" in text
        datas = [
            b.callback_data for row in markup.inline_keyboard for b in row
        ]
        assert "admin.calccontent" in datas and "admin" in datas

        row = await _get_row(mem_factory, "bmi", "en", "case_data")
        assert row.content == "Freshly edited case data"

    async def test_full_flow_arabic_ui_and_store(self, mem_factory):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx("ar")
        _, r2, _picker = await _open_editor(ctx, lang="ar", section="title")
        assert r2 == AdminState.CALC_CONTENT_EDIT_INPUT

        state, _msg = await _submit_draft(ctx, "عنوان معدّل", lang="ar", section="title")
        assert state == AdminState.CALC_CONTENT_PREVIEW
        result, cb = await _press_save(ctx, lang="ar", section="title")
        assert result == AdminState.CALC_CONTENT_VIEW
        text, _markup = _captured(cb)
        assert "تم الحفظ." in text
        assert "عنوان معدّل" in text

        row = await _get_row(mem_factory, "bmi", "ar", "title")
        assert row.title == "عنوان معدّل"
        en_row = await _get_row(mem_factory, "bmi", "en", "title")
        assert en_row.title != "عنوان معدّل"

    async def test_empty_message_rejected_then_retry_succeeds(self, mem_factory):
        from src.handlers.admin import AdminState, admin_calc_content_edit_receive

        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _open_editor(ctx, section="results")

        bad = _msg_update("   ")
        result = await admin_calc_content_edit_receive(bad, ctx)
        assert result == AdminState.CALC_CONTENT_EDIT_INPUT
        text, _ = _replied(bad)
        assert "must not be empty" in text
        before = await _get_row(mem_factory, "bmi", "en", "results")
        assert ctx.user_data["admin_calccontent_edit"]["section"] == "results"

        good = _msg_update("Valid replacement")
        state = await admin_calc_content_edit_receive(good, ctx)
        assert state == AdminState.CALC_CONTENT_PREVIEW
        still = await _get_row(mem_factory, "bmi", "en", "results")
        assert still.content == before.content

        _s, cb = await _press_save(ctx, section="results")
        row = await _get_row(mem_factory, "bmi", "en", "results")
        assert row.content == "Valid replacement"
        assert before.content != "Valid replacement"
        assert "Saved." in _captured(cb)[0]

    async def test_cancel_discards_pending_without_db_change(self, mem_factory):
        from src.handlers.admin import (
            AdminState,
            admin_calc_content_edit_cancel_callback,
        )

        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        ctx = _ctx()
        state, _msg = await _submit_draft(
            ctx, "Draft assessment text", section="assessment",
        )
        assert state == AdminState.CALC_CONTENT_PREVIEW
        assert await _snapshot(mem_factory) == before

        cancel = _cb_update("admin.calccontent.cancel:bmi:en")
        result = await admin_calc_content_edit_cancel_callback(cancel, ctx)
        assert result == AdminState.CALC_CONTENT_VIEW
        assert "admin_calccontent_edit" not in ctx.user_data

        text, _ = _captured(cancel)
        assert "Cancelled" in text
        assert await _snapshot(mem_factory) == before

    async def test_missing_row_error_lands_back_on_view(self, mem_factory):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        await _delete_row(mem_factory, "bmi", "en", "references")

        ctx = _ctx()
        _r1, r2, picker = await _open_editor(ctx, section="references")
        assert r2 == AdminState.CALC_CONTENT_VIEW
        text, _ = _captured(picker)
        assert "no stored row exists" in text
        assert "admin_calccontent_edit" not in ctx.user_data

    async def test_picker_lists_only_existing_sections(self, mem_factory):
        from src.handlers.admin import admin_calc_content_edit_select_callback

        await seed_calculator_content(session_factory=mem_factory)
        await _delete_row(mem_factory, "bmi", "en", "references")
        await _delete_row(mem_factory, "bmi", "en", "label")

        update = _cb_update("admin.calccontent.edit:bmi:en")
        result = await admin_calc_content_edit_select_callback(update, _ctx())
        assert result == 33  # AdminState.CALC_CONTENT_EDIT_SELECT

        _text, markup = _captured(update)
        datas = [
            b.callback_data for row in markup.inline_keyboard for b in row
        ]
        edit_datas = [d for d in datas if d.startswith("admin.calccontent.editsec:")]
        assert len(edit_datas) == 4
        assert all(":references" not in d and ":label" not in d for d in edit_datas)
        assert any(d.endswith(":title") for d in edit_datas)
        assert any(d.endswith(":case_data") for d in edit_datas)

    async def test_receive_without_pending_ends_cleanly(self, mem_factory):
        from src.handlers.admin import admin_calc_content_edit_receive

        update = _msg_update("random text")
        result = await admin_calc_content_edit_receive(update, _ctx())
        assert result == -1  # ConversationHandler.END
        text, _markup = _replied(update)
        assert "Cancelled" in text

    async def test_saved_view_reflects_change_immediately(self, mem_factory):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        state, _msg = await _submit_draft(
            ctx, "Brand new reference text", section="references",
        )
        assert state == AdminState.CALC_CONTENT_PREVIEW
        _s, cb = await _press_save(ctx, section="references")
        text, _ = _captured(cb)
        assert "Brand new reference text" in text
        # other stored sections still rendered alongside
        assert "[case_data]" in text


# ────────────────────────────────────────────────────────────────
# Regression guards
# ────────────────────────────────────────────────────────────────


class TestRegressions:
    async def test_conversation_builder_accepts_new_states(self):
        from src.handlers.admin import build_admin_conversation_handler

        handler = build_admin_conversation_handler()
        assert handler is not None

    async def test_locale_keys_present_both_languages(self):
        from src.i18n.keys import Keys

        required = [
            Keys.CALC_CONTENT_EDIT_BTN,
            Keys.CALC_CONTENT_EDIT_SELECT_TITLE,
            Keys.CALC_CONTENT_SEC_TITLE,
            Keys.CALC_CONTENT_SEC_REFERENCES,
            Keys.CALC_CONTENT_EDIT_HEADER,
            Keys.CALC_CONTENT_SAVED,
            Keys.CALC_CONTENT_EDIT_CANCELLED,
            Keys.CALC_CONTENT_ERR_EMPTY,
            Keys.CALC_CONTENT_ERR_NO_ROW,
            Keys.CALC_CONTENT_ERR_SLUG,
            Keys.CALC_CONTENT_ERR_LANG,
            Keys.CALC_CONTENT_ERR_SECTION,
        ]
        from src.i18n import t

        for loc in ("en", "ar"):
            for key in required:
                value = t(key, lang=loc)
                assert value != key, f"{key} missing for {loc}"

    async def test_no_banned_emojis_in_new_locale_values(self):
        banned = set("📋📊🔍📝📚✅⚠❌💡🩺💉🧮🧪🚨⬆⬇🔢📈")
        import json

        for loc in ("en", "ar"):
            raw = Path(f"src/i18n/locales/{loc}.json").read_text(encoding="utf-8")
            data = json.loads(raw)
            subtree = data["calc"]["admin"]
            for k, v in subtree.items():
                hit = set(v) & banned
                assert not hit, f"{loc}.{k}: {hit}"


# ────────────────────────────────────────────────────────────────
# Phase 5: verbatim multiline / formatting / placeholder storage
# ────────────────────────────────────────────────────────────────


class TestVerbatimStorage:
    async def test_multiline_and_edge_whitespace_preserved(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        literal = "  Line one\n\n    indented line\n\nLine four\n"
        ok = await content_service.update_content("bmi", "en", "case_data", literal)
        assert ok is True
        row = await _get_row(mem_factory, "bmi", "en", "case_data")
        assert row.content == literal

    async def test_supported_markup_preserved(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        literal = "<b>Bold</b> and <i>italic</i> with <code>42</code>\n• bullet"
        await content_service.update_content("bmi", "en", "results", literal)
        row = await _get_row(mem_factory, "bmi", "en", "results")
        assert row.content == literal

    async def test_placeholder_inside_multiline(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        literal = "{{estimated_weight}} kg\nTotal: {{total_volume}} ml/Day"
        await content_service.update_content(
            "maintenance_fluid", "ar", "results", literal,
        )
        row = await _get_row(mem_factory, "maintenance_fluid", "ar", "results")
        assert row.content == literal

    async def test_whitespace_only_still_rejected(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        with pytest.raises(ValueError, match="empty"):
            await content_service.update_content("bmi", "en", "title", "\n \t ")
        assert await _snapshot(mem_factory) == before


# ────────────────────────────────────────────────────────────────
# Phase 5: every editable section through the handler flow
# ────────────────────────────────────────────────────────────────


class TestEachEditableSection:
    @pytest.mark.parametrize(("section", "is_meta"), [
        ("title", True),
        ("label", True),
        ("case_data", False),
        ("results", False),
        ("assessment", False),
        ("references", False),
    ])
    async def test_flow_writes_expected_column_only(
        self, mem_factory, section, is_meta,
    ):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        seeded = await _get_row(mem_factory, "bmi", "ar", section)

        ctx = _ctx("ar")
        _, r2, _picker = await _open_editor(ctx, lang="ar", section=section)
        assert r2 == AdminState.CALC_CONTENT_EDIT_INPUT

        marker = f"NEW-{section}-AR"
        state, _msg = await _submit_draft(ctx, marker, lang="ar", section=section)
        assert state == AdminState.CALC_CONTENT_PREVIEW
        result, _cb = await _press_save(ctx, lang="ar", section=section)
        assert result == AdminState.CALC_CONTENT_VIEW

        row = await _get_row(mem_factory, "bmi", "ar", section)
        if is_meta:
            assert row.title == marker
            assert row.content == seeded.content
        else:
            assert row.content == marker
            assert row.title == seeded.title
            assert (
                row.position, row.visible, row.id,
            ) == (seeded.position, seeded.visible, seeded.id)


# ────────────────────────────────────────────────────────────────
# Phase 5: public renderer picks up saved edits immediately
# ────────────────────────────────────────────────────────────────


async def _render_public_page(factory, lang):
    """Real renderer output after prefetching DB rows for bmi."""
    from src.services.calculator_content_service import content_service

    content_service.db_enabled = True
    try:
        await content_service.prefetch("bmi", lang, session_factory=factory)
        return _render_bmi(lang)
    finally:
        content_service.clear_prefetch()
        content_service.db_enabled = False


def _render_bmi(lang):
    """Run the REAL public result renderer for BMI in one language."""
    from src.calculators.registry import get_calculator
    from src.handlers.calculator import _format_result
    from src.models.calculator_config import CalculatorConfig

    config = CalculatorConfig(
        calculator_slug="bmi", name="Body Mass Index", description="d",
        result_label="BMI", result_unit="kg/m²",
        enabled=True, display_order=1, inputs_json="[]",
    )
    values = {"weight": 70.0, "height": 175.0}
    return _format_result(get_calculator("bmi"), config, values, lang=lang)


class TestPublicRendererAfterSave:
    async def test_db_layer_on_with_no_edits_output_unchanged(self, mem_factory):
        """Seeding alone must not distort output: renders are stable and use
        exactly the stored seed values (DB wins over fallbacks by design)."""
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        rows_en = await content_service.fetch_rows("bmi", "en")
        rows_ar = await content_service.fetch_rows("bmi", "ar")

        svc = content_service
        svc.db_enabled = True
        try:
            await svc.prefetch("bmi", "en", session_factory=mem_factory)
            first_en = _render_bmi("en")
            await svc.prefetch("bmi", "en", session_factory=mem_factory)
            assert _render_bmi("en") == first_en
            assert f"<b>{rows_en['title'].title}</b>" in first_en

            await svc.prefetch("bmi", "ar", session_factory=mem_factory)
            first_ar = _render_bmi("ar")
            await svc.prefetch("bmi", "ar", session_factory=mem_factory)
            assert _render_bmi("ar") == first_ar
            assert f"<b>{rows_ar['title'].title}</b>" in first_ar
        finally:
            svc.clear_prefetch()
            svc.db_enabled = False

    async def test_flag_off_edits_have_no_effect(self, mem_factory):
        from src.services.calculator_content_service import content_service

        baseline_en = _render_bmi("en")
        await seed_calculator_content(session_factory=mem_factory)
        await content_service.update_content("bmi", "en", "title", "SHOULD NOT SHOW")

        svc = content_service
        assert svc.db_enabled is False
        try:
            assert _render_bmi("en") == baseline_en
        finally:
            svc.clear_prefetch()
            svc.db_enabled = False

    async def test_title_edit_surfaces_immediately_per_language(self, mem_factory):
        from src.services.calculator_content_service import content_service

        baseline_en = _render_bmi("en")
        baseline_ar = _render_bmi("ar")
        await seed_calculator_content(session_factory=mem_factory)

        # EN edit via the real handler flow
        ctx = _ctx()
        await _open_editor(ctx, lang="en", section="title")
        await admin_receive_helper(ctx, "[ Edited EN Title ]")

        svc = content_service
        svc.db_enabled = True
        try:
            await svc.prefetch("bmi", "en", session_factory=mem_factory)
            rendered = _render_bmi("en")
            assert "[ Edited EN Title ]" in rendered
            assert rendered != baseline_en

            await svc.prefetch("bmi", "ar", session_factory=mem_factory)
            assert _render_bmi("ar") == baseline_ar
        finally:
            svc.clear_prefetch()
            svc.db_enabled = False

        # AR edit never touches EN output
        ctx_ar = _ctx("ar")
        await _open_editor(ctx_ar, lang="ar", section="title")
        await admin_receive_helper(ctx_ar, "[ عنوان معدّل ]")

        svc.db_enabled = True
        try:
            await svc.prefetch("bmi", "ar", session_factory=mem_factory)
            ar_now = _render_bmi("ar")
            assert "[ عنوان معدّل ]" in ar_now

            await svc.prefetch("bmi", "en", session_factory=mem_factory)
            en_still = _render_bmi("en")
            assert "[ Edited EN Title ]" in en_still
            assert "[ عنوان معدّل ]" not in en_still
        finally:
            svc.clear_prefetch()
            svc.db_enabled = False

    async def test_label_and_references_surfacing(self, mem_factory):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)

        ctx = _ctx()
        await _open_editor(ctx, lang="en", section="label")
        await admin_receive_helper(ctx, "Edited Label")
        await _open_editor(ctx, lang="en", section="references")
        await admin_receive_helper(ctx, "Edited refs line 1\nrefs line 2")

        svc = content_service
        svc.db_enabled = True
        try:
            await svc.prefetch("bmi", "en", session_factory=mem_factory)
            rendered = _render_bmi("en")
            assert "Edited Label" in rendered
            assert "Edited refs line 1" in rendered
            assert "refs line 2" in rendered
        finally:
            svc.clear_prefetch()
            svc.db_enabled = False


async def admin_receive_helper(ctx, text):
    """Submit replacement text through the real flow, then press Save."""
    from src.handlers.admin import (
        admin_calc_content_edit_receive,
        admin_calc_content_preview_save_callback,
    )

    msg = _msg_update(text)
    await admin_calc_content_edit_receive(msg, ctx)
    pending = ctx.user_data["admin_calccontent_edit"]
    cb = _cb_update(
        f"admin.calccontent.save:"
        f"{pending['slug']}:{pending['lang']}:{pending['section']}",
    )
    await admin_calc_content_preview_save_callback(cb, ctx)


# ────────────────────────────────────────────────────────────────
# Phase 6: preview before save (real renderer, DB untouched)
# ────────────────────────────────────────────────────────────────


class TestPreviewFlow:
    async def test_draft_previews_without_db_write(self, mem_factory):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        ctx = _ctx()
        state, msg = await _submit_draft(ctx, "Draft body text")
        assert state == AdminState.CALC_CONTENT_PREVIEW
        assert await _snapshot(mem_factory) == before
        assert ctx.user_data["admin_calccontent_edit"]["text"] == "Draft body text"

        text, markup = _replied(msg)
        assert "Draft body text" in text
        assert "database is unchanged" in text
        assert "<b>[ " not in text  # brackets removed by Minimal Medical UI
        datas = [b.callback_data for row in markup.inline_keyboard for b in row]
        assert any(d.startswith("admin.calccontent.save:") for d in datas)
        assert any(d.startswith("admin.calccontent.pedit:") for d in datas)
        assert any(d.startswith("admin.calccontent.cancel:") for d in datas)

    async def test_preview_overlay_title_through_real_renderer(self, mem_factory):
        from src.handlers.admin import AdminState
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        state, msg = await _submit_draft(
            ctx, "[ Draft Title ]", section="title",
        )
        assert state == AdminState.CALC_CONTENT_PREVIEW
        text, _m = _replied(msg)
        # the REAL page header now carries the draft via the getter chain
        # (stored verbatim, so the draft's own brackets survive; wrapper adds one <b>)
        assert "<b>[ Draft Title ]</b>" in text
        assert "\u2500" * 5 not in text  # divider removed from the public renderer
        # overlay restored afterwards
        assert "title" not in content_service._rows

    async def test_preview_references_appear_in_live_page(self, mem_factory):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        state, msg = await _submit_draft(
            ctx, "UNIQUE-REF-TOKEN-42", section="references",
        )
        assert state == AdminState.CALC_CONTENT_PREVIEW
        text, _m = _replied(msg)
        label_pos = text.index("Live page preview:")
        assert text.index("UNIQUE-REF-TOKEN-42") < label_pos  # proposed block
        assert text.count("UNIQUE-REF-TOKEN-42") >= 2  # ALSO inside real page

    async def test_save_commits_selected_row_and_lands_on_viewer(self, mem_factory):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        ctx = _ctx()
        await _submit_draft(ctx, "Committed refs", section="references")
        state, cb = await _press_save(ctx, section="references")
        assert state == AdminState.CALC_CONTENT_VIEW
        after = await _snapshot(mem_factory)
        diffs = [k for k in before if before[k] != after[k]]
        assert diffs == [("bmi", "en", "references")]
        text, _markup = _captured(cb)
        assert "Saved." in text
        assert "Committed refs" in text
        assert "admin_calccontent_edit" not in ctx.user_data

    async def test_save_revalidates_when_row_vanished(self, mem_factory):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _submit_draft(ctx, "Ghost draft", section="references")
        await _delete_row(mem_factory, "bmi", "en", "references")

        state, cb = await _press_save(ctx, section="references")
        assert state == AdminState.CALC_CONTENT_VIEW
        text, _m = _captured(cb)
        assert "no stored row exists" in text
        assert await _get_row(mem_factory, "bmi", "en", "references") is None

    async def test_edit_preserves_draft_then_revision_wins(self, mem_factory):
        from src.handlers.admin import (
            AdminState,
            admin_calc_content_edit_receive,
            admin_calc_content_preview_edit_callback,
        )

        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        state, _msg = await _submit_draft(
            ctx, "Draft v1 unique-alpha", section="results",
        )
        assert state == AdminState.CALC_CONTENT_PREVIEW

        edit_cb = _cb_update("admin.calccontent.pedit:bmi:en:results")
        state2 = await admin_calc_content_preview_edit_callback(edit_cb, ctx)
        assert state2 == AdminState.CALC_CONTENT_EDIT_INPUT
        assert ctx.user_data["admin_calccontent_edit"]["text"] == "Draft v1 unique-alpha"
        header, _kb = _captured(edit_cb)
        assert "Draft v1 unique-alpha" in header

        rev = _msg_update("Draft v2 unique-beta")
        state3 = await admin_calc_content_edit_receive(rev, ctx)
        assert state3 == AdminState.CALC_CONTENT_PREVIEW
        ptext, _km = _replied(rev)
        assert "Draft v2 unique-beta" in ptext
        assert "unique-alpha" not in ptext

        _state, _cb = await _press_save(ctx, section="results")
        row = await _get_row(mem_factory, "bmi", "en", "results")
        assert row.content == "Draft v2 unique-beta"

    async def test_en_ar_independent_via_preview(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        en_before = (await _get_row(mem_factory, "map", "en", "title")).title

        ctx_ar = _ctx("ar")
        await _submit_draft(ctx_ar, "عنوان عربي", slug="map", lang="ar", section="title")
        await _press_save(ctx_ar, slug="map", lang="ar", section="title")
        assert (await _get_row(mem_factory, "map", "ar", "title")).title == "عنوان عربي"
        assert (await _get_row(mem_factory, "map", "en", "title")).title == en_before

        ctx_en = _ctx()
        await _submit_draft(ctx_en, "EN Draft", slug="map", lang="en", section="title")
        await _press_save(ctx_en, slug="map", lang="en", section="title")
        assert (await _get_row(mem_factory, "map", "en", "title")).title == "EN Draft"
        assert (await _get_row(mem_factory, "map", "ar", "title")).title == "عنوان عربي"

    async def test_multiline_placeholders_markup_verbatim(self, mem_factory):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        literal = "L1\n\n  <b>{{estimated_weight}}</b> \nend "
        ctx = _ctx()
        state, msg = await _submit_draft(ctx, literal, section="case_data")
        assert state == AdminState.CALC_CONTENT_PREVIEW
        text, _m = _replied(msg)
        assert f"Proposed content:\n{literal}" in text

        await _press_save(ctx, section="case_data")
        row = await _get_row(mem_factory, "bmi", "en", "case_data")
        assert row.content == literal

    async def test_stale_save_without_pending_is_safe(self, mem_factory):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        ctx = _ctx()  # no pending anywhere
        state, cb = await _press_save(ctx)
        assert state == AdminState.CALC_CONTENT_VIEW
        text, _m = _captured(cb)
        assert "Cancelled" in text
        assert await _snapshot(mem_factory) == before

    async def test_stale_save_triple_mismatch_is_safe(self, mem_factory):
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        ctx = _ctx()
        await _submit_draft(ctx, "Orphan draft", section="results")

        wrong = _cb_update("admin.calccontent.save:bmi:ar:title")
        state = await admin_save_direct(wrong, ctx)
        assert state == AdminState.CALC_CONTENT_VIEW
        assert "Cancelled" in _captured(wrong)[0]
        assert await _snapshot(mem_factory) == before
        assert "admin_calccontent_edit" not in ctx.user_data

    async def test_render_failure_falls_back_to_draft(self, mem_factory, monkeypatch):
        from src.handlers.admin import AdminState

        def _boom(*_args, **_kwargs):
            raise RuntimeError("nope")

        monkeypatch.setattr(
            "src.handlers.calculator._format_result", _boom,
        )
        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        ctx = _ctx()
        state, msg = await _submit_draft(ctx, "Fallback draft", section="case_data")
        assert state == AdminState.CALC_CONTENT_PREVIEW
        text, _m = _replied(msg)
        assert "Sample calculation unavailable" in text
        assert "Fallback draft" in text
        assert await _snapshot(mem_factory) == before

    async def test_sample_values_work_for_every_calculator(self):
        from src.calculators.registry import ALL_CALCULATORS
        from src.handlers.admin import _sample_calc_values

        assert len(ALL_CALCULATORS) >= 9
        for calc in ALL_CALCULATORS:
            values = _sample_calc_values(calc)
            result = calc.calculate(values)
            assert result is not None

    async def test_pediatric_weight_end_to_end_preview(self, mem_factory):
        """The motivating case: rewrite a Pediatric Weight page and preview."""
        from src.handlers.admin import AdminState

        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        state, msg = await _submit_draft(
            ctx,
            "Estimated weight: {{estimated_weight}} kg\nDouble-check before dosing.",
            slug="pediatric_weight", lang="en", section="results",
        )
        assert state == AdminState.CALC_CONTENT_PREVIEW
        text, _m = _replied(msg)
        assert "{{estimated_weight}}" in text
        assert "Live page preview:" in text

        _state, _cb = await _press_save(
            ctx, slug="pediatric_weight", lang="en", section="results",
        )
        row = await _get_row(mem_factory, "pediatric_weight", "en", "results")
        assert "Double-check before dosing." in row.content


async def admin_save_direct(cb_update, ctx):
    """Invoke the save callback directly (for mismatched/stale taps)."""
    from src.handlers.admin import admin_calc_content_preview_save_callback

    return await admin_calc_content_preview_save_callback(cb_update, ctx)


# ═══════════════════════ Phase 7: structure controls ═══════════════════════

from src.handlers.admin import AdminState  # noqa: E402
from src.i18n import Keys, t  # noqa: E402


def _struct_open(ctx, slug="bmi", lang="en"):
    from src.handlers.admin import admin_calc_content_struct_open_callback

    cb = _cb_update(f"admin.calccontent.struct:{slug}:{lang}")
    return admin_calc_content_struct_open_callback(cb, ctx)


async def _struct_tap(ctx, action, slug="bmi", lang="en", key=None):
    """Invoke a struct callback; returns (state, update)."""
    import importlib

    admin = importlib.import_module("src.handlers.admin")
    data = f"admin.calcstruct.{action}:{slug}:{lang}"
    if key:
        data = f"{data}:{key}"
    handler_map = {
        "up": "admin_calc_content_struct_move_callback",
        "down": "admin_calc_content_struct_move_callback",
        "vis": "admin_calc_content_struct_vis_callback",
        "preview": "admin_calc_content_struct_preview_callback",
        "save": "admin_calc_content_struct_save_callback",
        "cancel": "admin_calc_content_struct_cancel_callback",
    }
    handler = getattr(admin, handler_map[action])
    cb = _cb_update(data)
    state = await handler(cb, ctx)
    return state, cb


class TestStructureService:
    async def test_section_plan_defaults_to_canonical_when_no_rows(self):
        from src.services.calculator_content_service import content_service

        content_service.clear_prefetch()
        plan = content_service.section_plan("bmi", "en")
        assert plan == [
            ("case_data", True),
            ("results", True),
            ("assessment", True),
            ("references", True),
        ]

    async def test_prefetch_exposes_all_rows_including_invisible(
        self, mem_factory,
    ):
        from src.models.calculator_content import CalculatorContent
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        async with mem_factory() as session:
            from sqlalchemy import update as sa_update

            await session.execute(sa_update(CalculatorContent)
                .where(CalculatorContent.calculator_slug == "bmi",
                       CalculatorContent.lang == "en",
                       CalculatorContent.section_key == "case_data")
                .values(visible=False))
            await session.commit()

        content_service.db_enabled = True
        try:
            await content_service.prefetch("bmi", "en", session_factory=mem_factory)
            assert "case_data" in content_service._all_rows
            assert "case_data" not in content_service._rows
            assert content_service.section_plan("bmi", "en")[0] == (
                "case_data", False,
            )
        finally:
            content_service.clear_prefetch()
            content_service.db_enabled = False

    async def test_save_structure_rejects_unknown_slug_and_lang(self, mem_factory):
        from src.services.calculator_content_service import content_service

        with pytest.raises(ValueError) as exc:
            await content_service.save_structure(
                "nope", "en",
                [{"section_key": "results", "visible": False}],
            )
        assert str(exc.value) == "unknown_slug"
        with pytest.raises(ValueError) as exc:
            await content_service.save_structure(
                "bmi", "de",
                [{"section_key": "results", "visible": False}],
            )
        assert str(exc.value) == "bad_lang"

    async def test_save_structure_rejects_duplicate_positions(self, mem_factory):
        from src.services.calculator_content_service import content_service

        with pytest.raises(ValueError) as exc:
            await content_service.save_structure("bmi", "en", [
                {"section_key": "results", "position": 7},
                {"section_key": "assessment", "position": 7},
            ])
        assert str(exc.value) == "dup_position"

    async def test_save_structure_missing_row_aborts_whole_batch(
        self, mem_factory,
    ):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        async with mem_factory() as session:
            from sqlalchemy import delete as sa_delete

            from src.models.calculator_content import CalculatorContent

            await session.execute(sa_delete(CalculatorContent).where(
                CalculatorContent.calculator_slug == "bmi",
                CalculatorContent.lang == "en",
                CalculatorContent.section_key == "references",
            ))
            await session.commit()

        saved = await content_service.save_structure("bmi", "en", [
            {"section_key": "case_data", "position": 11},
        ])
        assert saved is True

        before = await _snapshot(mem_factory)
        aborted = await content_service.save_structure("bmi", "en", [
            {"section_key": "results", "visible": False},
            {"section_key": "references", "visible": False},
        ])
        assert aborted is False
        assert await _snapshot(mem_factory) == before


class TestStructVisibilityUI:
    async def test_hide_one_section_persists_only_that_row(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        st_before = await _snapshot(mem_factory)
        state, _cb = await _struct_tap(ctx, "vis", key="results")
        assert state == AdminState.CALC_CONTENT_STRUCT
        state, _cb = await _struct_tap(ctx, "save")
        assert state == AdminState.CALC_CONTENT_VIEW
        hidden = await _get_row(mem_factory, "bmi", "en", "results")
        assert hidden.visible is False
        untouched_en = await _get_row(mem_factory, "bmi", "en", "case_data")
        assert untouched_en.visible is True
        untouched_ar = await _get_row(mem_factory, "bmi", "ar", "results")
        assert untouched_ar.visible is True
        after = await _snapshot(mem_factory)
        diffs = {
            key for key in set(st_before) | set(after)
            if st_before.get(key) != after.get(key)
        }
        assert diffs == {("bmi", "en", "results")}

    async def test_show_again_restores_visibility(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        await _struct_tap(ctx, "vis", key="references")
        await _struct_tap(ctx, "save")
        row = await _get_row(mem_factory, "bmi", "en", "references")
        assert row.visible is False

        await _struct_open(ctx)
        await _struct_tap(ctx, "vis", key="references")
        await _struct_tap(ctx, "save")
        row = await _get_row(mem_factory, "bmi", "en", "references")
        assert row.visible is True

    async def test_hidden_section_disappears_from_public_renderer(
        self, mem_factory,
    ):
        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        await _struct_tap(ctx, "vis", key="results")
        await _struct_tap(ctx, "save")

        page = await _render_public_page(mem_factory, "en")
        assert "Results:" not in page
        assert "Case Data" in page
        assert "Clinical Assessment" in page
        assert "Reference Notes" in page

    async def test_hidden_row_keeps_content_intact_in_db(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        original = await _get_row(mem_factory, "bmi", "en", "assessment")
        ctx = _ctx()
        await _struct_open(ctx)
        await _struct_tap(ctx, "vis", key="assessment")
        await _struct_tap(ctx, "save")
        row = await _get_row(mem_factory, "bmi", "en", "assessment")
        assert row.visible is False
        assert row.title == original.title
        assert row.content == original.content
        assert row.created_at == original.created_at

    async def test_visibility_en_ar_independent(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        ctx_ar = _ctx("ar")
        await _struct_open(ctx_ar, lang="ar")
        await _struct_tap(ctx_ar, "vis", lang="ar", key="case_data")
        await _struct_tap(ctx_ar, "save", lang="ar")

        en_row = await _get_row(mem_factory, "bmi", "en", "case_data")
        ar_row = await _get_row(mem_factory, "bmi", "ar", "case_data")
        assert en_row.visible is True
        assert ar_row.visible is False


class TestStructOrderingUI:
    async def test_move_up_swaps_positions(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        await _struct_tap(ctx, "up", key="assessment")
        state, _cb = await _struct_tap(ctx, "save")
        assert state == AdminState.CALC_CONTENT_VIEW
        asm = await _get_row(mem_factory, "bmi", "en", "assessment")
        res = await _get_row(mem_factory, "bmi", "en", "results")
        assert asm.position == 20
        assert res.position == 30

    async def test_move_down_swaps_positions(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        await _struct_tap(ctx, "down", key="case_data")
        await _struct_tap(ctx, "save")
        cd = await _get_row(mem_factory, "bmi", "en", "case_data")
        res = await _get_row(mem_factory, "bmi", "en", "results")
        assert cd.position == 20
        assert res.position == 10

    async def test_first_section_cannot_move_up(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        state, _cb = await _struct_tap(ctx, "up", key="case_data")
        assert state == AdminState.CALC_CONTENT_STRUCT
        state, _cb = await _struct_tap(ctx, "save")
        assert state == AdminState.CALC_CONTENT_VIEW
        assert await _snapshot(mem_factory) == before

    async def test_last_section_cannot_move_down(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        state, _cb = await _struct_tap(ctx, "down", key="references")
        assert state == AdminState.CALC_CONTENT_STRUCT
        state, _cb = await _struct_tap(ctx, "save")
        assert state == AdminState.CALC_CONTENT_VIEW
        ref = await _get_row(mem_factory, "bmi", "en", "references")
        assert ref.position == 40
        assert await _snapshot(mem_factory) == before

    async def test_order_reflected_by_real_renderer(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        await _struct_tap(ctx, "down", key="case_data")
        await _struct_tap(ctx, "save")
        page = await _render_public_page(mem_factory, "en")
        idx_res = page.index("<b>Calculated Metrics")
        idx_case = page.index("<b>Case Data")
        assert idx_res < idx_case

    async def test_ordering_en_ar_independent(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        ctx_ar = _ctx("ar")
        await _struct_open(ctx_ar, lang="ar")
        await _struct_tap(ctx_ar, "up", lang="ar", key="references")
        await _struct_tap(ctx_ar, "save", lang="ar")
        ar_ref = await _get_row(mem_factory, "bmi", "ar", "references")
        en_ref = await _get_row(mem_factory, "bmi", "en", "references")
        assert ar_ref.position == 30
        assert en_ref.position == 40


class TestStructPreviewAndSave:
    async def test_struct_preview_performs_zero_db_writes(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        await _struct_tap(ctx, "vis", key="results")
        await _struct_tap(ctx, "down", key="case_data")
        before = await _snapshot(mem_factory)
        state, _cb = await _struct_tap(ctx, "preview")
        assert state == AdminState.CALC_CONTENT_STRUCT_PREVIEW
        assert await _snapshot(mem_factory) == before

    async def test_struct_preview_uses_real_renderer_format(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        _state, cb = await _struct_tap(ctx, "preview")
        text, _kb = _captured(cb)
        divider = t(Keys.CALC_DIVIDER, lang="en")
        assert text.startswith("Structure \u2014 ")
        assert "<b>Body Mass Index (BMI)</b>" in text
        assert divider not in text  # divider removed entirely
        assert "<b>Case Data</b>" in text

    async def test_struct_cancel_discards_and_writes_nothing(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        await _struct_tap(ctx, "vis", key="results")
        await _struct_tap(ctx, "up", key="references")
        before = await _snapshot(mem_factory)
        state, _cb = await _struct_tap(ctx, "cancel")
        assert state == AdminState.CALC_CONTENT_VIEW
        assert await _snapshot(mem_factory) == before
        assert "admin_calcstruct" not in ctx.user_data

    async def test_struct_save_persists_exactly_intended_changes(
        self, mem_factory,
    ):
        await seed_calculator_content(session_factory=mem_factory)
        originals = {
            key: await _get_row(mem_factory, "bmi", "en", key)
            for key in ("case_data", "results", "assessment", "references")
        }
        ctx = _ctx()
        await _struct_open(ctx)
        await _struct_tap(ctx, "vis", key="results")
        await _struct_tap(ctx, "up", key="assessment")
        state, _cb = await _struct_tap(ctx, "save")
        assert state == AdminState.CALC_CONTENT_VIEW

        expected_pos = {"case_data": 10, "assessment": 20,
                        "results": 30, "references": 40}
        for key, orig in originals.items():
            row = await _get_row(mem_factory, "bmi", "en", key)
            assert row.id == orig.id
            assert row.title == orig.title
            assert row.content == orig.content
            assert row.lang == orig.lang
            assert row.section_key == orig.section_key
            assert row.created_at == orig.created_at
            assert row.position == expected_pos[key]
            assert row.visible == (key != "results")


class TestStructSafety:
    async def test_unknown_slug_falls_back_to_list(self, mem_factory):
        state = await _struct_open(_ctx(), slug="ghost_calc")
        assert state == AdminState.CALC_CONTENT_LIST

    async def test_missing_standard_rows_lands_on_view(self, mem_factory):
        from sqlalchemy import insert

        from src.models.calculator_content import CalculatorContent
        from src.services.calculator_content_service import META_KEY_TITLE

        async with mem_factory() as session:
            await session.execute(insert(CalculatorContent).values(
                calculator_slug="pediatric_weight", lang="en",
                section_key=META_KEY_TITLE, title="PW",
                content=None, position=0, visible=True,
            ))
            await session.commit()
        state = await _struct_open(_ctx(), slug="pediatric_weight")
        assert state == AdminState.CALC_CONTENT_VIEW

    async def test_stale_pending_save_is_safe(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        ctx = _ctx()
        state, cb = await _struct_tap(ctx, "save")
        assert state == AdminState.CALC_CONTENT_VIEW
        text, _kb = _captured(cb)
        assert "Structure saved." not in text
        assert await _snapshot(mem_factory) == before

    async def test_duplicate_position_batch_rejected_with_note(
        self, mem_factory,
    ):
        from src.services.calculator_content_service import content_service

        await seed_calculator_content(session_factory=mem_factory)
        ctx = _ctx()
        await _struct_open(ctx)
        st = ctx.user_data["admin_calcstruct"]
        for item in st["items"]:
            if item["key"] in ("results", "assessment"):
                item["position"] = 25

        before = await _snapshot(mem_factory)
        cb = _cb_update("admin.calcstruct.save:bmi:en")
        from src.handlers.admin import admin_calc_content_struct_save_callback

        state = await admin_calc_content_struct_save_callback(cb, ctx)
        assert state == AdminState.CALC_CONTENT_STRUCT
        text, kb = _captured(cb)
        assert "Duplicate section positions" in text
        assert kb is not None
        assert await _snapshot(mem_factory) == before
        assert content_service is not None

    async def test_route_dispatcher_handles_menu_state_presses(
        self, mem_factory,
    ):
        from src.handlers.admin import admin_calc_content_struct_route_callback

        await seed_calculator_content(session_factory=mem_factory)
        before = await _snapshot(mem_factory)
        ctx = _ctx()
        cb = _cb_update("admin.calcstruct.vis:bmi:en:results")
        state = await admin_calc_content_struct_route_callback(cb, ctx)
        assert state == AdminState.CALC_CONTENT_VIEW
        assert await _snapshot(mem_factory) == before
