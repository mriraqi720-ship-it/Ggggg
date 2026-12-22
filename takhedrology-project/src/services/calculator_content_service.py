"""Read-side content service for calculator display content.

Single indirection layer between the result renderer and its content
sources. Fallback chain:

    DB content   -> active only when ``db_enabled`` AND a matching
                    visible row was prefetched
    i18n content -> active (calc.* keys)
    hardcoded    -> active (calculator definitions / caller defaults)

Phase 1 delegated entirely to i18n/definitions. Phase 2 adds an opt-in,
flag-gated DB layer (``calculator_contents`` table). With the flag off,
or with no matching rows, output is byte-for-byte identical to Phase 1.
"""

import logging
from typing import Any

from sqlalchemy import select

from src.i18n import Keys, t

logger = logging.getLogger(__name__)

SECTION_CASE_DATA = "case_data"
SECTION_RESULTS = "results"
SECTION_ASSESSMENT = "assessment"
SECTION_REFERENCES = "references"

META_KEY_TITLE = "title"
META_KEY_LABEL = "label"

_SECTION_KEY_TO_I18N = {
    SECTION_CASE_DATA: Keys.CALC_SECTION_INPUTS,
    SECTION_RESULTS: Keys.CALC_SECTION_RESULT,
    SECTION_ASSESSMENT: Keys.CALC_SECTION_INTERPRETATION,
    SECTION_REFERENCES: Keys.CALC_SECTION_REFERENCE,
}

VIEWER_SECTION_KEYS = (
    META_KEY_TITLE,
    META_KEY_LABEL,
    SECTION_CASE_DATA,
    SECTION_RESULTS,
    SECTION_ASSESSMENT,
    SECTION_REFERENCES,
)


class CalculatorContentService:
    """Retrieve calculator display content by slug + language + key."""

    def __init__(self) -> None:
        self.db_enabled = False
        self._rows: dict[str, Any] = {}
        self._all_rows: dict[str, Any] = {}

    async def prefetch(self, slug: str, lang: str | None, session_factory: Any = None) -> None:
        """Load content rows for one render; no-op when disabled.

        ``_rows`` keeps only VISIBLE rows (the getters' source, unchanged);
        ``_all_rows`` keeps every row so structure (visibility/order) is
        observable without extra queries.
        """
        self._rows = {}
        self._all_rows = {}
        if not self.db_enabled:
            return
        from src.core.database.engine import async_session_factory as default_factory
        from src.models.calculator_content import CalculatorContent

        factory = session_factory or default_factory
        try:
            async with factory() as session:
                result = await session.execute(
                    select(CalculatorContent).where(
                        CalculatorContent.calculator_slug == slug,
                        CalculatorContent.lang == (lang or "en"),
                    )
                )
                all_rows = {
                    row.section_key: row for row in result.scalars().all()
                }
                self._all_rows = all_rows
                self._rows = {
                    key: row for key, row in all_rows.items()
                    if bool(getattr(row, "visible", True))
                }
        except Exception:
            logger.exception("calculator content prefetch failed; using fallbacks")
            self._rows = {}
            self._all_rows = {}

    def clear_prefetch(self) -> None:
        """Drop any prefetched DB rows (used between renders/tests)."""
        self._rows = {}
        self._all_rows = {}

    _STANDARD_ORDER = (
        SECTION_CASE_DATA,
        SECTION_RESULTS,
        SECTION_ASSESSMENT,
        SECTION_REFERENCES,
    )

    def section_plan(self, slug: str, lang: str | None) -> list[tuple[str, bool]]:
        """Display plan for the standard sections: ``[(key, visible), ...]``.

        Order comes from the stored rows' ``position`` column; sections
        without a row fall back to their canonical position and are always
        visible. With no DB involvement at all the plan equals the fixed
        historical order, so renderer output stays byte-for-byte identical.
        """
        plan: list[tuple[int, str, bool]] = []
        for idx, key in enumerate(self._STANDARD_ORDER):
            row = self._all_rows.get(key)
            if row is None:
                plan.append((idx, key, True))
            else:
                position = getattr(row, "position", idx)
                visible = bool(getattr(row, "visible", True))
                plan.append(
                    (position if position is not None else idx, key, visible),
                )
        plan.sort(key=lambda item: (item[0], item[1]))
        return [(key, visible) for _, key, visible in plan]

    async def fetch_rows(
        self, slug: str, lang: str | None, session_factory: Any = None,
    ) -> dict[str, Any]:
        """Return the ACTUAL stored rows for slug+lang, keyed by section.

        Unlike the getters above this performs NO fallback resolution:
        absent keys mean no row exists. Invisible rows are included so
        the admin viewer can display their visibility state.
        """
        from src.core.database.engine import async_session_factory as default_factory
        from src.models.calculator_content import CalculatorContent

        factory = session_factory or default_factory
        try:
            async with factory() as session:
                result = await session.execute(
                    select(CalculatorContent)
                    .where(
                        CalculatorContent.calculator_slug == slug,
                        CalculatorContent.lang == (lang or "en"),
                    )
                    .order_by(CalculatorContent.position, CalculatorContent.id)
                )
                return {
                    row.section_key: row for row in result.scalars().all()
                }
        except Exception:
            logger.exception("calculator content fetch failed for %s/%s", slug, lang)
            return {}

    def validate_content(
        self,
        slug: str,
        lang: str,
        section_key: str,
        text: str,
    ) -> None:
        """Static validation only — raises ``ValueError``, touches nothing.

        Codes: ``unknown_slug`` | ``bad_lang`` | ``bad_section`` | ``empty``.
        """
        from src.calculators.registry import get_calculator

        if get_calculator(slug) is None:
            raise ValueError("unknown_slug")
        if lang not in ("en", "ar"):
            raise ValueError("bad_lang")
        if section_key not in VIEWER_SECTION_KEYS:
            raise ValueError("bad_section")
        if not text or not text.strip():
            raise ValueError("empty")

    async def update_content(
        self,
        slug: str,
        lang: str,
        section_key: str,
        text: str,
        session_factory: Any = None,
    ) -> bool:
        """Update ONE stored row's editable text. Returns False if absent.

        Static validation raises ``ValueError``:
            - ``unknown_slug``  — slug not in the calculator registry
            - ``bad_lang``      — lang not in {"en", "ar"}
            - ``bad_section``   — section_key not a known viewer key
            - ``empty``         — text empty/whitespace-only

        The row is matched on the exact ``(slug, lang, section_key)``
        triple; missing rows are NEVER created. ``position``,
        ``visible``, ``created_at`` and the identity columns are left
        untouched; ``updated_at`` refreshes via the model ``onupdate``.
        Text is stored VERBATIM — no trimming, no normalization; newlines,
        spaces, placeholders and markup survive byte-for-byte. Meta rows
        ("title"/"label") write the ``title`` column; standard sections
        write ``content``. Empty validation still operates on the stripped
        text so whitespace-only input stays rejected.
        """
        self.validate_content(slug, lang, section_key, text)

        from src.core.database.engine import async_session_factory as default_factory
        from src.models.calculator_content import CalculatorContent

        factory = session_factory or default_factory
        value = text
        try:
            async with factory() as session:
                result = await session.execute(
                    select(CalculatorContent).where(
                        CalculatorContent.calculator_slug == slug,
                        CalculatorContent.lang == lang,
                        CalculatorContent.section_key == section_key,
                    )
                )
                row = result.scalar_one_or_none()
                if row is None:
                    return False
                if section_key in (META_KEY_TITLE, META_KEY_LABEL):
                    row.title = value
                else:
                    row.content = value
                await session.commit()
                return True
        except Exception:
            logger.exception(
                "calculator content update failed for %s/%s/%s",
                slug, lang, section_key,
            )
            return False

    def validate_structure_updates(
        self,
        slug: str,
        lang: str,
        updates: list[dict[str, Any]],
    ) -> None:
        """Static validation for structure changes — raises ``ValueError``.

        Codes: ``unknown_slug`` | ``bad_lang`` | ``bad_section`` |
        ``bad_update`` (empty/unknown fields) | ``dup_position`` (two
        updates in one batch claim the same position).
        """
        from src.calculators.registry import get_calculator

        standard = self._STANDARD_ORDER
        if get_calculator(slug) is None:
            raise ValueError("unknown_slug")
        if lang not in ("en", "ar"):
            raise ValueError("bad_lang")
        seen_positions: dict[int, str] = {}
        for change in updates:
            key = change.get("section_key")
            if key not in standard:
                raise ValueError("bad_section")
            if "visible" not in change and "position" not in change:
                raise ValueError("bad_update")
            extra = set(change) - {"section_key", "visible", "position"}
            if extra:
                raise ValueError("bad_update")
            position = change.get("position")
            if position is not None:
                if not isinstance(position, int) or isinstance(position, bool):
                    raise ValueError("bad_update")
                other = seen_positions.get(position)
                if other is not None and other != key:
                    raise ValueError("dup_position")
                seen_positions[position] = key

    async def save_structure(
        self,
        slug: str,
        lang: str,
        updates: list[dict[str, Any]],
        session_factory: Any = None,
    ) -> bool:
        """Persist visibility/order changes for ONE slug+lang scope.

        Each update is ``{"section_key", "visible"?, "position"?}``; only
        the provided fields are written. Rows are matched on the exact
        ``(slug, lang, section_key)`` triple and are NEVER created; a
        missing row aborts the whole batch (transaction rollback) and the
        method returns ``False``. Identity columns, ``title``, ``content``
        and ``created_at`` stay untouched; ``updated_at`` refreshes via
        the model ``onupdate``.
        """
        self.validate_structure_updates(slug, lang, updates)

        from src.core.database.engine import async_session_factory as default_factory
        from src.models.calculator_content import CalculatorContent

        factory = session_factory or default_factory
        try:
            async with factory() as session:
                result = await session.execute(
                    select(CalculatorContent).where(
                        CalculatorContent.calculator_slug == slug,
                        CalculatorContent.lang == lang,
                        CalculatorContent.section_key.in_(
                            [c["section_key"] for c in updates],
                        ),
                    )
                )
                rows = {
                    row.section_key: row for row in result.scalars().all()
                }
                for change in updates:
                    row = rows.get(change["section_key"])
                    if row is None:
                        await session.rollback()
                        return False
                    if change.get("visible") is not None:
                        row.visible = bool(change["visible"])
                    if change.get("position") is not None:
                        row.position = int(change["position"])
                await session.commit()
                return True
        except Exception:
            logger.exception(
                "calculator structure save failed for %s/%s", slug, lang,
            )
            return False

    def _db_title(self, key: str) -> str | None:
        row = self._rows.get(key)
        if row is not None and getattr(row, "title", None):
            return row.title
        return None

    def _db_content(self, key: str) -> str | None:
        row = self._rows.get(key)
        if row is not None and getattr(row, "content", None):
            return row.content
        return None

    def get_section(self, slug: str, lang: str | None, key: str) -> str | None:
        """Section header text for a known section key; None if unknown."""
        db_value = self._db_title(key)
        if db_value is not None:
            return db_value
        i18n_key = _SECTION_KEY_TO_I18N.get(key)
        if i18n_key is None:
            return None
        return t(i18n_key, lang=lang)

    def get_title(self, slug: str, lang: str | None, fallback: str) -> str:
        """Calculator title; English returns the fallback unchanged."""
        db_value = self._db_title(META_KEY_TITLE)
        if db_value is not None:
            return db_value
        key = f"calc.names.{slug}"
        if not lang or lang == "en":
            return fallback
        translated = t(key, lang=lang)
        return fallback if translated == key else translated

    def get_label(self, slug: str, lang: str | None, fallback: str) -> str:
        """Result label; DB override or the definition-provided label."""
        db_value = self._db_title(META_KEY_LABEL)
        if db_value is not None:
            return db_value
        return fallback

    def get_reference(self, slug: str, lang: str | None, fallback: str) -> str:
        """Reference notes text; English returns the fallback unchanged."""
        db_value = self._db_content(SECTION_REFERENCES)
        if db_value is not None:
            return db_value
        key = f"calc.references.{slug}"
        if not lang or lang == "en":
            return fallback
        translated = t(key, lang=lang)
        return fallback if translated == key else translated

    def get_annotation(self, slug: str, lang: str | None, key: str) -> str | None:
        """Admin-authored annotation for a dynamic section (or None).

        Reads the stored ``content`` column of the section row — case_data,
        results or assessment. Renderers append this text AFTER their
        dynamically generated rows, so calculated values are never replaced.
        Absent/empty content means "no annotation" and output stays
        byte-identical to the pure-dynamic render.
        """
        return self._db_content(key)


content_service = CalculatorContentService()
