"""Deterministic seed/import of calculator content into the database.

Phase 2 baseline snapshot: seeded values reproduce the CURRENT rendered
output exactly (registry names, i18n section headers, effective
reference notes, definition result labels). No wording is improved,
translated or normalized here.

Usage:
    python -m src.services.calculator_content_seed
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import select

from src.calculators.registry import get_calculator
from src.i18n import Keys, t
from src.models.calculator_content import CalculatorContent

LANGS = ("en", "ar")

SAMPLE_VALUES: dict[str, dict[str, Any]] = {
    "bmi": {"weight": 70, "height": 175},
    "map": {"sbp": 120, "dbp": 80},
    "ett": {"age_group": "Adult"},
    "ibw": {"sex": "Male", "height": 170},
    "acid_base_balance": {"ph": 7.4, "paco2": 40, "hco3": 24, "na": 140, "cl": 104},
    "pediatric_weight": {"age_unit": "Months", "age_months": 7},
    "maintenance_fluid": {"weight": 20},
    "fluid_deficit": {"weight": 20, "hours": 12},
    "blood_loss_replacement": {"blood_loss": 500},
}

_SECTION_POSITIONS = {
    "title": 0,
    "label": 1,
    "case_data": 10,
    "results": 20,
    "assessment": 30,
    "references": 40,
}

# Final UI specification overrides, applied on top of the generically
# derived rows. Keyed by (slug, lang, section_key); values replace the
# matching row fields. Admin edits made AFTER seeding are preserved in
# the live database — this map only governs fresh/refreshed baselines.
_ROW_OVERRIDES: dict[tuple[str, str, str], dict[str, Any]] = {
    # Blood Loss Replacement uses "Calculations / الحسابات" as its
    # results heading instead of the generic one.
    ("blood_loss_replacement", "en", "results"): {"title": "Calculations:"},
    ("blood_loss_replacement", "ar", "results"): {"title": "الحسابات:"},
    # Maintenance Fluid's notes section is titled "المعادلة / Formula".
    ("maintenance_fluid", "ar", "references"): {"title": "المعادلة:"},
    ("maintenance_fluid", "en", "references"): {"title": "Formula:"},
    # ETT notes section uses the definite-article heading from the final
    # specification.
    ("ett", "ar", "references"): {"title": "الملاحظات المرجعية:"},
}


def _effective_reference(slug: str, reference: str | None, lang: str) -> str | None:
    """Reference text exactly as the renderer resolves it today."""
    if not reference:
        return None
    if lang == "en":
        return reference
    translated = t(f"calc.references.{slug}", lang=lang)
    return reference if translated == f"calc.references.{slug}" else translated


def _localized_name(slug: str, fallback: str, lang: str) -> str:
    """Seed titles from the same source the renderer falls back to."""
    from src.i18n import t

    key = f"calc.names.{slug}"
    translated = t(key, lang=lang)
    return fallback if translated == key else translated


def build_seed_rows() -> list[dict[str, Any]]:
    """Return the deterministic baseline rows (no DB access)."""
    from src.services.calculator_content_service import (
        _SECTION_KEY_TO_I18N,
        SECTION_ASSESSMENT,
        SECTION_CASE_DATA,
        SECTION_RESULTS,
    )

    section_meta = (
        ("case_data", SECTION_CASE_DATA),
        ("results", SECTION_RESULTS),
        ("assessment", SECTION_ASSESSMENT),
    )
    rows: list[dict[str, Any]] = []
    for slug in _all_slugs():
        calc = get_calculator(slug)
        if calc is None:
            continue
        label = calc.calculate(SAMPLE_VALUES[slug]).label
        for lang in LANGS:
            rows.append({
                "calculator_slug": slug, "lang": lang,
                "section_key": "title",
                "title": _localized_name(slug, calc.name, lang),
                "content": None, "position": _SECTION_POSITIONS["title"],
            })
            rows.append({
                "calculator_slug": slug, "lang": lang,
                "section_key": "label", "title": label,
                "content": None, "position": _SECTION_POSITIONS["label"],
            })
            for key, const in section_meta:
                rows.append({
                    "calculator_slug": slug, "lang": lang,
                    "section_key": key,
                    "title": t(_SECTION_KEY_TO_I18N[const], lang=lang),
                    "content": None,
                    "position": _SECTION_POSITIONS[key],
                })
            rows.append({
                "calculator_slug": slug, "lang": lang,
                "section_key": "references",
                "title": t(Keys.CALC_SECTION_REFERENCE, lang=lang),
                "content": _effective_reference(slug, calc.reference, lang),
                "position": _SECTION_POSITIONS["references"],
            })

    for row in rows:
        override = _ROW_OVERRIDES.get(
            (row["calculator_slug"], row["lang"], row["section_key"]),
        )
        if override:
            row.update(override)
    return rows


def _all_slugs() -> list[str]:
    from src.calculators.registry import all_calculator_slugs
    return sorted(all_calculator_slugs())


async def seed_calculator_content(session_factory: Any = None) -> int:
    """Upsert the baseline rows; returns the number of rows ensured."""
    from src.core.database.engine import async_session_factory as default_factory

    factory = session_factory or default_factory
    seed_rows = build_seed_rows()
    async with factory() as session:
        for row in seed_rows:
            result = await session.execute(
                select(CalculatorContent).where(
                    CalculatorContent.calculator_slug == row["calculator_slug"],
                    CalculatorContent.lang == row["lang"],
                    CalculatorContent.section_key == row["section_key"],
                )
            )
            existing = result.scalar_one_or_none()
            if existing is None:
                session.add(CalculatorContent(**row))
            else:
                existing.title = row["title"]
                existing.content = row["content"]
                existing.position = row["position"]
                existing.visible = True
        await session.commit()
    return len(seed_rows)


def main() -> None:
    count = asyncio.run(seed_calculator_content())
    print(f"Ensured {count} calculator content rows.")


if __name__ == "__main__":
    main()
