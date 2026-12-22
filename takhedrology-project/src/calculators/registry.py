"""Calculator registry — lookup by slug, filter by enabled status."""

from __future__ import annotations

from src.calculators.definitions import ALL_CALCULATORS, CalculatorDef

_REGISTRY: dict[str, CalculatorDef] = {c.slug: c for c in ALL_CALCULATORS}


def get_calculator(slug: str) -> CalculatorDef | None:
    """Return calculator definition by slug, or None."""
    return _REGISTRY.get(slug)


def get_enabled_calculators(enabled_slugs: set[str] | None = None) -> list[CalculatorDef]:
    """Return calculators sorted by display_order.

    If *enabled_slugs* is provided, only those slugs are included.
    Otherwise all calculators are returned.
    """
    if enabled_slugs is not None:
        calcs = [c for c in ALL_CALCULATORS if c.slug in enabled_slugs]
    else:
        calcs = list(ALL_CALCULATORS)
    calcs.sort(key=lambda c: c.display_order)
    return calcs


def all_calculator_slugs() -> list[str]:
    """Return all registered calculator slugs in display order."""
    return [c.slug for c in sorted(ALL_CALCULATORS, key=lambda c: c.display_order)]
