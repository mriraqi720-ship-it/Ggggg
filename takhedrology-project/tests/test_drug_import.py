"""Regression tests for the drug Excel importer mapping.

Covers the complete, centralized field mapping (FIELD_MAPPINGS) — every
supported drug field/section must have a mapping, "Side effect" (singular)
must map to the canonical side_effects section, unknown columns must be
reported as unmapped, blank cells must not create sections, updates must
not duplicate sections, and the dry-run must classify every column.
"""

import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest
from openpyxl import Workbook

os.environ["TAKHEDROLOGY_TESTING"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# File-backed test DB (in-memory SQLite breaks across pytest-asyncio loops)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_import_test_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test.db")

_test_engine = create_async_engine(
    f"sqlite+aiosqlite:///{_TEST_DB_PATH}",
    echo=False,
    future=True,
    poolclass=NullPool,
)
_test_session_factory = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)

import src.core.database.engine as _engine_mod
_engine_mod.engine = _test_engine
_engine_mod.async_session_factory = _test_session_factory

from src.core.database.base import Base
import src.models  # noqa: F401  (registers all tables)
from src.core.database.seed import seed_all


@pytest.fixture(scope="module", autouse=True)
def _setup_db():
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


def _make_xlsx(headers: list[str], rows: list[list]) -> str:
    """Write a temporary xlsx and return its path."""
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    path = os.path.join(_TEST_DB_DIR, f"wb_{abs(hash(tuple(headers)))}.xlsx")
    wb.save(path)
    wb.close()
    return path


async def _admin_user_id() -> int:
    from src.models.user import User

    async with _test_session_factory() as session:
        user = (
            await session.execute(select(User).where(User.telegram_id == 1330250174))
        ).scalar_one()
        return user.id


# ── A. Every supported Excel column has a mapping ────────────────────


def test_field_mapping_registry_complete():
    """Every FIELD_MAPPINGS alias resolves; all canonical fields are importable."""
    from src.services.drug_import_service import (
        DETAIL_FIELDS,
        FIELD_MAPPINGS,
        HEADER_ALIASES,
        ORDERED_FIELDS,
        SECTION_FIELDS,
    )

    for fm in FIELD_MAPPINGS:
        key = fm["key"]
        for alias in fm["aliases"]:
            assert HEADER_ALIASES[alias] == key, f"alias '{alias}' -> {key}"

    # Canonical drug module free-text sections must all be importable.
    from src.config.module_sections import MODULE_SECTIONS

    drug_section_keys = {s["key"] for s in MODULE_SECTIONS["drugs"]}
    # references/media/mcqs are structured (not text) sections — they live in
    # separate tables and are intentionally ignored, not imported.
    assert {"general_info", *drug_section_keys} - {
        "references", "media", "mcqs", "general_info", *drug_section_keys,
    } <= set(ORDERED_FIELDS)

    # All canonical DrugDetail columns must be importable.
    canonical_detail = {
        "generic_name", "trade_names", "drug_class", "route", "pregnancy_category",
        "controlled_drug", "onset", "duration", "metabolism", "elimination", "half_life",
    }
    assert canonical_detail <= DETAIL_FIELDS | SECTION_FIELDS
    for key in canonical_detail:
        assert key in ORDERED_FIELDS, f"canonical field {key} not importable"


def test_side_effect_singular_mapped():
    """'Side effect' (singular) must map to the canonical side_effects section."""
    from src.services.drug_import_service import HEADER_ALIASES, analyze_workbook

    assert HEADER_ALIASES["side effect"] == "side_effects"

    path = _make_xlsx(
        ["Generic name", "Side effect"],
        [["Test Drug A", "Hypotension\nBradycardia"]],
    )
    result = asyncio.run(analyze_workbook(path, file_name="side_effect.xlsx", lang="en"))
    assert result.unmapped_columns == []
    targets = [target for _, target in result.mapping]
    assert any("Side Effects" in target or "side_effects" in target for target in targets)


# ── C. Full import lands in the correct sections ─────────────────────


def test_full_import_lands_in_correct_sections():
    """An Excel file with ALL supported fields imports into the right places."""
    from src.services.drug_import_service import analyze_workbook, perform_import

    path = _make_xlsx(
        [
            "Generic name", "Trade name", "class", "short description",
            "general info", "indication", "contraindication", "dosage",
            "kinetics", "Side effect", "Notes",
            "Route", "Pregnancy", "Controlled", "Onset", "Duration",
            "Metabolism", "Elimination", "Half-life",
        ],
        [[
            "Full Drug", "Brand A.Brand B", "Opioid", "Short desc",
            "General info text", "Indication text", "Contraindication text", "Dosage text",
            "Kinetics text", "Side effect text", "Pearls text",
            "IV", "C", "II", "5 min", "30 min", "Hepatic", "Renal", "2 h",
        ]],
    )
    result = asyncio.run(analyze_workbook(path, file_name="full.xlsx", lang="en"))
    assert result.unmapped_columns == []
    assert len(result.rows) == 1 and result.rows[0].valid

    async def _run():
        created_by = await _admin_user_id()
        async with _test_session_factory() as session:
            outcome = await perform_import(result, session=session, created_by=created_by)
        return outcome

    outcome = asyncio.run(_run())
    assert outcome.success
    assert outcome.created == ["Full Drug"]

    async def _verify():
        from src.models.drug_detail import DrugDetail
        from src.models.topic import Topic
        from src.models.topic_section import TopicSection

        async with _test_session_factory() as session:
            topic = (
                await session.execute(
                    select(Topic).where(Topic.title == "Full Drug")
                )
            ).scalar_one()
            detail = (
                await session.execute(
                    select(DrugDetail).where(DrugDetail.topic_id == topic.id)
                )
            ).scalar_one()
            sections = {
                s.section_key: s.section_data
                for s in (
                    await session.execute(
                        select(TopicSection).where(TopicSection.topic_id == topic.id)
                    )
                ).scalars()
            }
            return topic, detail, sections

    topic, detail, sections = asyncio.run(_verify())

    assert topic.description == "Short desc"

    assert detail.generic_name == "Full Drug"
    assert detail.trade_names_list == ["Brand A", "Brand B"]
    assert detail.drug_class == "Opioid"
    assert detail.route == "IV"
    assert detail.pregnancy_category == "C"
    assert detail.controlled_drug == "II"
    assert detail.onset == "5 min"
    assert detail.duration == "30 min"
    assert detail.metabolism == "Hepatic"
    assert detail.elimination == "Renal"
    assert detail.half_life == "2 h"

    assert sections.get("general_info") == "General info text"
    assert sections.get("indications") == "Indication text"
    assert sections.get("contraindications") == "Contraindication text"
    assert sections.get("dosage") == "Dosage text"
    assert sections.get("pharmacokinetics") == "Kinetics text"
    assert sections.get("side_effects") == "Side effect text"
    assert sections.get("clinical_pearls") == "Pearls text"


# ── D. Unknown column is reported as unmapped ────────────────────────


def test_unknown_column_reported_unmapped():
    from src.services.drug_import_service import analyze_workbook

    path = _make_xlsx(
        ["Generic name", "Totally Unknown Column"],
        [["Unknown Drug", "x"]],
    )
    result = asyncio.run(analyze_workbook(path, file_name="unknown.xlsx", lang="en"))
    assert result.unmapped_columns == ["Totally Unknown Column"]
    assert "Totally Unknown Column" not in [
        label for label, _ in result.mapping
    ]


# ── E. Empty cells do not create sections ────────────────────────────


def test_empty_cells_do_not_create_sections():
    from src.services.drug_import_service import analyze_workbook, perform_import

    path = _make_xlsx(
        ["Generic name", "Side effect", "Indication"],
        [["Empty Sections Drug", None, "Only indication filled"]],
    )
    result = asyncio.run(analyze_workbook(path, file_name="empty.xlsx", lang="en"))
    assert result.rows[0].sections == {"indications": "Only indication filled"}

    async def _run():
        created_by = await _admin_user_id()
        async with _test_session_factory() as session:
            outcome = await perform_import(result, session=session, created_by=created_by)
        return outcome

    outcome = asyncio.run(_run())
    assert outcome.success

    async def _verify():
        from src.models.topic import Topic
        from src.models.topic_section import TopicSection

        async with _test_session_factory() as session:
            topic = (
                await session.execute(
                    select(Topic).where(Topic.title == "Empty Sections Drug")
                )
            ).scalar_one()
            rows = (
                await session.execute(
                    select(TopicSection).where(TopicSection.topic_id == topic.id)
                )
            ).scalars().all()
            return {r.section_key: r.section_data for r in rows}

    sections = asyncio.run(_verify())
    assert sections == {"indications": "Only indication filled"}


# ── F. Updates do not duplicate sections ─────────────────────────────


def test_update_does_not_duplicate_sections():
    from src.services.drug_import_service import analyze_workbook, perform_import

    path = _make_xlsx(
        ["Generic name", "Side effect"],
        [["Update Drug", "Original side effects"]],
    )
    result = asyncio.run(analyze_workbook(path, file_name="update1.xlsx", lang="en"))

    async def _run():
        created_by = await _admin_user_id()
        async with _test_session_factory() as session:
            return await perform_import(result, session=session, created_by=created_by)

    first = asyncio.run(_run())
    assert first.created == ["Update Drug"]

    # Re-import with changed content — must update, not duplicate.
    path2 = _make_xlsx(
        ["Generic name", "Side effect"],
        [["Update Drug", "Updated side effects"]],
    )
    result2 = asyncio.run(analyze_workbook(path2, file_name="update2.xlsx", lang="en"))

    async def _run2():
        created_by = await _admin_user_id()
        async with _test_session_factory() as session:
            return await perform_import(result2, session=session, created_by=created_by)

    second = asyncio.run(_run2())
    assert second.updated == ["Update Drug"]
    assert second.created == []

    async def _verify():
        from src.models.topic import Topic
        from src.models.topic_section import TopicSection

        async with _test_session_factory() as session:
            topic = (
                await session.execute(
                    select(Topic).where(Topic.title == "Update Drug")
                )
            ).scalar_one()
            rows = (
                await session.execute(
                    select(TopicSection).where(TopicSection.topic_id == topic.id)
                )
            ).scalars().all()
            return rows

    rows = asyncio.run(_verify())
    by_key = {r.section_key: r.section_data for r in rows}
    assert len(rows) == 1
    assert by_key["side_effects"] == "Updated side effects"


# ── G. Dry-run reports all mappings before confirmation ──────────────


def test_dry_run_reports_all_mappings():
    from src.services.drug_import_service import analyze_workbook

    headers = ["Generic name", "Indication", "Side effect", "Notes"]
    path = _make_xlsx(headers, [["Dry Run Drug", "Ind", "SE", "Notes text"]])
    result = asyncio.run(analyze_workbook(path, file_name="dryrun.xlsx", lang="en"))

    mapped_labels = [label for label, _ in result.mapping]
    assert mapped_labels == headers, "dry-run must classify every column"
    assert result.unmapped_columns == []


# ── Similar-column validation (requirement 7) ────────────────────────


def test_similar_unmapped_column_is_flagged():
    """A column that looks like a supported field but is unmapped must be flagged."""
    from src.services.drug_import_service import analyze_workbook

    path = _make_xlsx(
        ["Generic name", "Side Effects!"],
        [["Drug X", "SE"]],
    )
    result = asyncio.run(analyze_workbook(path, file_name="similar.xlsx", lang="en"))
    assert result.unmapped_columns == ["Side Effects!"]
    assert result.similar_columns, "similar-column validation must flag 'Side Effects!'"
    label, hints = result.similar_columns[0]
    assert label == "Side Effects!"
    assert "side_effects" in hints


# ── G2. Real corrected workbook maps fully (the original bug) ────────


def test_real_corrected_workbook_maps_fully():
    """The actual 'Takhderology 2 - corrected.xlsx' must have zero unmapped
    columns — 'Side effect' (singular) was the regression that triggered
    the importer rewrite."""
    from src.services.drug_import_service import analyze_workbook

    path = Path(__file__).resolve().parent / "data" / "Takhderology_2_corrected.xlsx"
    if not path.exists():
        pytest.skip("corrected workbook fixture not present")

    result = asyncio.run(analyze_workbook(str(path), file_name="Takhderology 2 - corrected.xlsx", lang="en"))
    assert result.unmapped_columns == []
    assert any("Side Effects" in target for _, target in result.mapping)
    assert result.valid_count == 8
