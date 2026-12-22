"""Phase 2 tests: calculator_contents DB layer, seeding, parity, fallbacks.

Safety model under test:
    - DB lookups are gated behind ``content_service.db_enabled`` (off by
      default in production).
    - With the flag off, or with zero matching rows, rendering is
      byte-for-byte identical to the Phase 1 (i18n-only) behaviour.
"""

import sqlite3

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.calculators.registry import get_calculator
from src.core.database.base import Base
from src.models.calculator_config import CalculatorConfig
from src.models.calculator_content import CalculatorContent
from src.services import calculator_content_service as ccs_module
from src.services.calculator_content_seed import (
    LANGS,
    SAMPLE_VALUES,
    build_seed_rows,
    seed_calculator_content,
)

ALL_SLUGS = sorted(SAMPLE_VALUES.keys())


@pytest.fixture
async def mem_factory():
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


def _config(slug):
    name = get_calculator(slug).name
    return CalculatorConfig(
        calculator_slug=slug, name=name, description="d",
        enabled=True, display_order=10, inputs_json="[]",
    )


async def _render(slug, lang, factory=None):
    """Render through the real pipeline exactly as calc_do_callback does."""
    from src.handlers.calculator import _format_result
    svc = ccs_module.content_service
    try:
        if factory is not None:
            svc.db_enabled = True
            await svc.prefetch(slug, lang, session_factory=factory)
        else:
            svc.db_enabled = False
            svc.clear_prefetch()
        return _format_result(
            get_calculator(slug), _config(slug),
            dict(SAMPLE_VALUES[slug]), lang=lang,
        )
    finally:
        svc.clear_prefetch()
        svc.db_enabled = False



def _seed_title(slug: str, fallback: str, lang: str) -> str:
    """Mirror the seeder/renderer title source (calc.names.<slug>)."""
    from src.i18n import t

    key = f"calc.names.{slug}"
    translated = t(key, lang=lang)
    return fallback if translated == key else translated

class TestSeeding:
    def test_seed_rows_deterministic_and_complete(self):
        assert build_seed_rows() == build_seed_rows()
        assert len(build_seed_rows()) == len(ALL_SLUGS) * len(LANGS) * 6

    def test_seed_values_reproduce_current_sources(self):
        from src.i18n import Keys, t
        from src.services.calculator_content_seed import _ROW_OVERRIDES
        by_key = {(r["calculator_slug"], r["lang"], r["section_key"]): r
                  for r in build_seed_rows()}
        for slug in ALL_SLUGS:
            calc = get_calculator(slug)
            for lang in LANGS:
                expected_title = _seed_title(slug, calc.name, lang)
                assert by_key[(slug, lang, "title")]["title"] == expected_title
                label = calc.calculate(dict(SAMPLE_VALUES[slug])).label
                assert by_key[(slug, lang, "label")]["title"] == label
                assert by_key[(slug, lang, "case_data")]["title"] == t(
                    Keys.CALC_SECTION_INPUTS, lang=lang)
                ref_row = by_key[(slug, lang, "references")]
                expected_ref = (
                    calc.reference if lang == "en"
                    else t(f"calc.references.{slug}", lang=lang)
                )
                assert ref_row["content"] == expected_ref
                # Final-spec overrides must land on the matching rows
                override = _ROW_OVERRIDES.get((slug, lang, "results"))
                if override:
                    assert by_key[(slug, lang, "results")]["title"] == \
                        override["title"]

    def test_blood_loss_heading_override_applied(self):
        row = {(r["calculator_slug"], r["lang"], r["section_key"]): r
               for r in build_seed_rows()}
        assert row[
            ("blood_loss_replacement", "ar", "results")
        ]["title"] == "الحسابات:"
        assert row[
            ("blood_loss_replacement", "en", "results")
        ]["title"] == "Calculations:"

    async def test_seed_upsert_is_idempotent(self, mem_factory):
        n1 = await seed_calculator_content(session_factory=mem_factory)
        n2 = await seed_calculator_content(session_factory=mem_factory)
        assert n1 == n2 == 108
        async with mem_factory() as session:
            from sqlalchemy import func, select
            count = await session.execute(
                select(func.count()).select_from(CalculatorContent)
            )
            assert count.scalar() == 108


# ────────────────────────────────────────────────────────────────
# Parity: DB-backed render must equal current render, byte-for-byte
# ────────────────────────────────────────────────────────────────


class TestParity:
    async def test_all_calculators_both_locales_identical(self, mem_factory):
        """Two freshly seeded databases must render identically, and the
        DB-backed render must equal the flag-off baseline EXCEPT where the
        final-spec row overrides intentionally upgrade the presentation
        (blood_loss results heading)."""
        await seed_calculator_content(session_factory=mem_factory)
        for slug in ALL_SLUGS:
            for lang in LANGS:
                db_a = await _render(slug, lang, factory=mem_factory)
                baseline = await _render(slug, lang)
                if (slug, lang) == ("blood_loss_replacement", "en"):
                    assert "<b>Calculations</b>" in db_a
                    assert "<b>Calculated Metrics</b>" in baseline
                elif (slug, lang) == ("blood_loss_replacement", "ar"):
                    assert "<b>\u0627\u0644\u062d\u0633\u0627\u0628\u0627\u062a</b>" in db_a
                    assert "<b>\u0627\u0644\u0642\u064a\u0627\u0633\u0627\u062a \u0627\u0644\u0645\u062d\u0633\u0648\u0628\u0629</b>" in baseline
                elif (slug, lang) in [("ett", "ar"),
                                      ("maintenance_fluid", "ar"),
                                      ("maintenance_fluid", "en")]:
                    # final-spec heading overrides are DB-driven
                    assert db_a != baseline
                    assert baseline.splitlines()[-1] in db_a
                else:
                    assert db_a == baseline, f"{slug}/{lang}"

    async def test_flag_off_with_seeded_db_still_i18n(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        baseline = await _render("bmi", "ar")
        assert "Body Mass Index (BMI)" in baseline

    def test_service_disabled_by_default(self):
        assert ccs_module.content_service.db_enabled is False


# ────────────────────────────────────────────────────────────────
# Fallback behaviour with DB layer enabled
# ────────────────────────────────────────────────────────────────


class TestFallbacks:
    async def test_empty_table_falls_back_to_i18n(self, mem_factory):
        for slug, lang in (("bmi", "en"), ("map", "ar")):
            baseline = await _render(slug, lang)
            seeded_empty = await _render(slug, lang, factory=mem_factory)
            assert seeded_empty == baseline

    async def test_unknown_slug_uses_fallback(self, mem_factory):
        svc = ccs_module.CalculatorContentService()
        svc.db_enabled = True
        await svc.prefetch("nope", "ar", session_factory=mem_factory)
        assert svc.get_title("nope", "ar", "FB Title") == "FB Title"

    async def test_unknown_section_key_safe(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        svc = ccs_module.content_service
        try:
            svc.db_enabled = True
            await svc.prefetch("bmi", "en", session_factory=mem_factory)
            assert svc.get_section("bmi", "en", "bogus") is None
        finally:
            svc.clear_prefetch()
            svc.db_enabled = False

    async def test_missing_locale_falls_back(self, mem_factory):
        await seed_calculator_content(session_factory=mem_factory)
        baseline = await _render("bmi", "fr")
        seeded = await _render("bmi", "fr", factory=mem_factory)
        assert seeded == baseline

    async def test_partial_population_overrides_only_present_fields(
        self, mem_factory,
    ):
        from src.i18n import Keys, t
        async with mem_factory() as session:
            session.add(CalculatorContent(
                calculator_slug="bmi", lang="en",
                section_key="title", title="Custom Title",
                position=0, visible=True,
            ))
            session.add(CalculatorContent(
                calculator_slug="bmi", lang="en",
                section_key="references",
                title=t(Keys.CALC_SECTION_REFERENCE, lang="en"),
                content="Custom reference prose.",
                position=40, visible=True,
            ))
            await session.commit()

        text = await _render("bmi", "en", factory=mem_factory)

        assert "<b>Custom Title</b>" in text
        assert "Custom reference prose." in text
        # untouched fields keep existing sources
        expected_heading = t(Keys.CALC_SECTION_INPUTS, lang='en')
        if expected_heading.endswith((':', '\uff1a')):
            expected_heading = expected_heading[:-1]
        assert f"<b>{expected_heading}</b>" in text
        assert "• BMI:" in text  # definition label survives
        assert "Normal range" not in text  # i18n ref replaced by DB row

    async def test_invisible_rows_are_ignored(self, mem_factory):
        async with mem_factory() as session:
            session.add(CalculatorContent(
                calculator_slug="bmi", lang="en",
                section_key="title", title="Hidden Title",
                position=0, visible=False,
            ))
            await session.commit()
        baseline = await _render("bmi", "en")
        rendered = await _render("bmi", "en", factory=mem_factory)
        assert rendered == baseline

    async def test_label_override_via_db(self, mem_factory):
        async with mem_factory() as session:
            session.add(CalculatorContent(
                calculator_slug="bmi", lang="en",
                section_key="label", title="Quetelet Index",
                position=1, visible=True,
            ))
            await session.commit()
        text = await _render("bmi", "en", factory=mem_factory)
        assert "• Quetelet Index:" in text


# ────────────────────────────────────────────────────────────────
# Model constraints
# ────────────────────────────────────────────────────────────────


class TestModelConstraints:
    async def test_unique_triplet_enforced(self, mem_factory):
        from sqlalchemy.exc import IntegrityError
        await seed_calculator_content(session_factory=mem_factory)
        async with mem_factory() as session:
            session.add(CalculatorContent(
                calculator_slug="bmi", lang="en",
                section_key="title", title="Dup",
                position=0, visible=True,
            ))
            with pytest.raises(IntegrityError):
                await session.commit()

    def test_model_defaults_and_repr(self):
        cols = CalculatorContent.__table__.c
        # python-side defaults are applied at flush time, so inspect them
        assert cols.position.default.arg == 0
        assert cols.visible.default.arg is True
        assert cols.lang.default.arg == "en"
        assert cols.title.nullable and cols.content.nullable
        row = CalculatorContent(
            calculator_slug="bmi", lang="en", section_key="title",
        )
        assert "bmi" in repr(row) and "title" in repr(row)


# ────────────────────────────────────────────────────────────────
# Alembic migration (isolated temp DB — dev DB never touched)
# ────────────────────────────────────────────────────────────────


class TestMigration:
    def test_upgrade_downgrade_cycle(self, tmp_path, monkeypatch):
        from alembic import command
        from alembic.config import Config
        from sqlalchemy import create_engine

        db_path = tmp_path / "mig.db"
        url = f"sqlite+aiosqlite:///{db_path}"

        # Legacy revisions replay environment-sensitively (79495fb8ad13
        # diffs live model metadata), so a full chain from scratch is
        # not reproducible.  Instead: build the pre-migration schema
        # directly from models, stamp it at the previous head, and run
        # ONLY our revision.
        sync_engine = create_engine(f"sqlite:///{db_path}")
        for table in Base.metadata.sorted_tables:
            if table.name != "calculator_contents":
                table.create(bind=sync_engine)
        sync_engine.dispose()

        from src.config import settings
        monkeypatch.setattr(settings, "database_url", url, raising=False)

        cfg = Config("alembic.ini")
        cfg.set_main_option("script_location", "migrations")

        command.stamp(cfg, "f00000000001")
        # Scope to the calculator-contents revision: newer revisions (e.g.
        # h00000000001, which adds media.file_id) replay against a schema
        # already built from the current models, so only our revision runs.
        command.upgrade(cfg, "g00000000001")

        conn = sqlite3.connect(db_path)
        cols = {r[1] for r in conn.execute(
            "PRAGMA table_info(calculator_contents)")}
        expected = {
            "id", "calculator_slug", "lang", "section_key",
            "title", "content", "position", "visible",
            "created_at", "updated_at",
        }
        assert expected <= cols
        indexes = {r[1] for r in conn.execute(
            "PRAGMA index_list(calculator_contents)")}
        assert "idx_calculator_content_lookup" in indexes

        # unique constraint enforced on the migrated schema
        conn.execute(
            "INSERT INTO calculator_contents "
            "(calculator_slug, lang, section_key, position, visible) "
            "VALUES ('bmi', 'en', 'title', 0, 1)"
        )
        try:
            conn.execute(
                "INSERT INTO calculator_contents "
                "(calculator_slug, lang, section_key, position, visible) "
                "VALUES ('bmi', 'en', 'title', 1, 1)"
            )
            raised = False
        except sqlite3.IntegrityError:
            raised = True
        assert raised, "unique constraint missing"
        conn.close()  # release lock before downgrade runs

        # downgrade exactly one step removes only the new table
        command.downgrade(cfg, "-1")
        conn = sqlite3.connect(db_path)
        tables_after = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        conn.close()
        assert "calculator_contents" not in tables_after
        assert "calculator_configs" in tables_after  # existing tables intact
